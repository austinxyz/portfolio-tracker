"""What a trade row is allowed to say about how the shares arrived.

`trades.action` has only buy and sell, so an RSU vest and a cash purchase
are the SAME ROW SHAPE. Anything summing buys as "money I put in" overstates
by the vested amount -- on production data one year's vesting was a sizeable
fraction of the buy total, and correcting it moved the year's net contribution
WITHOUT CHANGING ITS SIGN, so nothing on screen would have shown it.

NULL means cash. Not "unknown" -- cash is the overwhelming default and a
tri-state would need a third thing for the reader to interpret. The one
non-null value is written by the backfill and by nothing else today.

ONE VALUE IN THE ENUM, deliberately. `espp` and `sell_to_cover` are not
pre-declared: a value with no instances behind it reads as a case somebody
handled, and nobody has.

Asserted against a real session rather than read off the model, because the
constraint is declared twice (here and in the migration) and only the
database enforces either declaration.
"""

from datetime import date

import pytest
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, SQLModel, create_engine, select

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
    acct = Account(user_id=USER, name="ETRADE", tax_type=TaxType.taxable)
    session.add(acct)
    session.commit()
    session.refresh(acct)
    row = Lot(
        user_id=USER,
        account_id=acct.id,
        ticker="EBAY",
        current_shares=190,
        avg_cost=93.61,
        avg_cost_source="markdown",
    )
    session.add(row)
    session.commit()
    session.refresh(row)
    return row


def _buy(lot, **kw):
    return Trade(
        lot_id=lot.id,
        action=TradeAction.buy,
        shares=190,
        price=93.61,
        trade_date=date(2026, 3, 17),
        **kw,
    )


def test_a_cash_buy_and_a_vest_can_both_be_stored(session, lot):
    session.add(_buy(lot, kind=None))
    session.add(_buy(lot, kind="rsu_vest"))
    session.commit()

    stored = sorted(
        (t.kind for t in session.exec(select(Trade)).all()),
        key=lambda k: (k is not None, k),
    )
    assert stored == [None, "rsu_vest"]


def test_an_unknown_kind_is_refused(session, lot):
    # The other half. A constraint that accepts everything passes the test
    # above, and this repository has shipped a CHECK that did exactly that.
    session.add(_buy(lot, kind="espp"))
    with pytest.raises(IntegrityError):
        session.commit()


def test_kind_defaults_to_null_rather_than_empty_string(session, lot):
    # An empty string would satisfy "not a vest" while failing the CHECK,
    # and it would make `where kind is null` -- the cash predicate the flow
    # split is built on -- silently miss every row written without a kind.
    session.add(_buy(lot))
    session.commit()

    stored = session.exec(select(Trade)).one()
    assert stored.kind is None
