"""Which broker a `broker_gl` cost basis came from, and the pair that holds.

`cost_basis_source` says WHICH KIND OF FILE a figure was read out of;
`cost_basis_broker` says WHO produced it. Folding the second into the first
would mean a new value in the source CHECK for every broker, and it would
change the meaning of the five rows already carrying `broker_gl`.

The pairing constraint is the load-bearing one, for the same reason the
0005 pair is: it makes two states unrepresentable rather than merely
unlikely -- "came from a broker statement, nobody knows whose", and
"attributed to a broker but not read off one". A reconciliation that meets
either has nothing to do but guess.

Asserted against a real session rather than read off the model: the
constraint is declared twice, here and in migration 0009, and only the
database enforces either declaration.
"""

import uuid
from datetime import date

import pytest
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, SQLModel, create_engine

from app.models import Account, Lot, TaxType, Trade, TradeAction

USER = "user-under-test"


@pytest.fixture()
def session():
    engine = create_engine("sqlite://")
    SQLModel.metadata.create_all(engine)
    with Session(engine) as s:
        yield s


@pytest.fixture()
def lot(session):
    acct = Account(user_id=USER, name="Chase", tax_type=TaxType.taxable)
    session.add(acct)
    session.commit()
    session.refresh(acct)
    row = Lot(user_id=USER, account_id=acct.id, ticker="MCHI",
              current_shares=50, avg_cost=79.08, avg_cost_source="markdown")
    session.add(row)
    session.commit()
    session.refresh(row)
    return row


def _sell(lot, **kwargs):
    fields = dict(
        lot_id=lot.id,
        action=TradeAction.sell,
        shares=50,
        price=55.52,
        trade_date=date(2026, 5, 22),
        cost_basis_per_share=79.0796,
        cost_basis_source="broker_gl",
    )
    fields.update(kwargs)
    return Trade(**fields)


class TestTheSourceAndTheBrokerTravelTogether:
    def test_broker_gl_without_a_broker_is_refused(self, session, lot):
        session.add(_sell(lot, cost_basis_broker=None))
        with pytest.raises(IntegrityError):
            session.commit()

    def test_a_broker_on_a_non_broker_source_is_refused(self, session, lot):
        # The other direction, and it is not symmetric decoration: a figure
        # this app computed itself, labelled with a broker's name, is how a
        # replayed estimate ends up being read as a tax document.
        session.add(_sell(lot, cost_basis_source="replayed",
                          cost_basis_broker="chase"))
        with pytest.raises(IntegrityError):
            session.commit()

    def test_a_broker_with_no_source_at_all_is_refused(self, session, lot):
        # The case three-valued logic gives away for free if the constraint
        # is written the obvious way. `(cost_basis_source = 'broker_gl')` is
        # NULL, not false, when the source is NULL, and `NULL = true` is
        # NULL, which a CHECK ACCEPTS. So a buy -- which necessarily has no
        # source, since 0005 pairs source with the basis -- could carry a
        # broker's name, and that is one of the two states this pair exists
        # to make unrepresentable.
        session.add(_sell(lot, cost_basis_per_share=None,
                          cost_basis_source=None, cost_basis_broker="chase"))
        with pytest.raises(IntegrityError):
            session.commit()

    def test_broker_gl_with_a_broker_is_accepted(self, session, lot):
        session.add(_sell(lot, cost_basis_broker="chase"))
        session.commit()  # must not raise

    def test_a_non_broker_source_without_a_broker_is_accepted(self, session, lot):
        # The control. Without it, a constraint that refused everything would
        # pass both refusal cases above.
        session.add(_sell(lot, cost_basis_source="replayed",
                          cost_basis_broker=None))
        session.commit()

    @pytest.mark.parametrize("broker", ["etrade", "chase", "fidelity"])
    def test_the_three_brokers_are_accepted(self, session, lot, broker):
        session.add(_sell(lot, cost_basis_broker=broker))
        session.commit()

    def test_an_unknown_broker_is_refused(self, session, lot):
        session.add(_sell(lot, cost_basis_broker="a bank, probably"))
        with pytest.raises(IntegrityError):
            session.commit()


class TestTheBrokerTermColumns:
    def test_they_default_to_null_rather_than_zero(self, session, lot):
        # NULL and 0 are different claims. 0 says the broker reported no
        # short-term gain on this disposal; NULL says the broker did not
        # split it -- which is Fidelity's whole file, and E*TRADE's.
        row = _sell(lot, cost_basis_broker="etrade")
        session.add(row)
        session.commit()
        session.refresh(row)
        assert row.realized_short_term_broker is None
        assert row.realized_long_term_broker is None

    def test_they_hold_a_split_when_the_broker_gave_one(self, session, lot):
        row = _sell(lot, cost_basis_broker="chase",
                    realized_short_term_broker=-981.26,
                    realized_long_term_broker=0.0)
        session.add(row)
        session.commit()
        session.refresh(row)
        # Zero is storable and distinct from absent: Chase does report a
        # zero half on a sale that was entirely one term.
        assert row.realized_short_term_broker == -981.26
        assert row.realized_long_term_broker == 0.0
