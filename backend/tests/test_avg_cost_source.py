"""Where a lot's `avg_cost` came from, enforced by the database.

`trades.cost_basis_per_share` has carried `cost_basis_source` beside it since
0005, with a CHECK that makes the two live and die together. The comment on
that constraint gives the reason, and it applies here word for word: without
it "a cost basis whose origin is unknown" is a representable state, and every
reconciliation afterwards has to decide what to do with it.

`lots.avg_cost` had nothing. On 2026-08-17 thirty-three of them were changed
by hand to the broker's figures, and in the database those values are
indistinguishable from the ones transcribed out of positions.md years ago.

Asserted against a real session rather than read off the model, because the
constraints are declared twice -- here and in 0010 -- and only the database
enforces either declaration.
"""

from datetime import date

import pytest
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, SQLModel, create_engine, select

from app.models import Account, Lot, TaxType

USER = "user-under-test"


@pytest.fixture()
def session():
    engine = create_engine("sqlite://")
    SQLModel.metadata.create_all(engine)
    with Session(engine) as s:
        yield s


@pytest.fixture()
def account(session):
    acct = Account(user_id=USER, name="E*TRADE", tax_type=TaxType.taxable)
    session.add(acct)
    session.commit()
    session.refresh(acct)
    return acct


def _add(session, account, ticker_override=None, **kw):
    session.add(Lot(user_id=USER, account_id=account.id,
                    ticker=ticker_override or "EBAY",
                    current_shares=2622, **kw))
    session.commit()


class TestAValueMustSayWhereItCameFrom:
    def test_a_cost_without_a_source_is_refused(self, session, account):
        # The state the whole change exists to make unrepresentable: a
        # figure sitting in the column with nothing saying whether anyone
        # ever checked it.
        with pytest.raises(IntegrityError):
            _add(session, account, avg_cost=45.5937)

    def test_a_source_without_a_cost_is_refused(self, session, account):
        with pytest.raises(IntegrityError):
            _add(session, account, avg_cost_source="broker_sheet",
                 avg_cost_as_of=date(2026, 8, 17))

    def test_neither_is_a_legal_row(self, session, account):
        # "No cost recorded" and "a cost of unknown origin" are different
        # states, and only the second one is being outlawed. Lots imported
        # from transactions alone really do have no cost.
        _add(session, account, ticker_override="NOCOST")

        assert session.query(Lot).filter(Lot.ticker == "NOCOST").one().avg_cost is None


class TestTheImplicitLotSaysWhereItsCostCameFrom:
    def test_a_lot_created_by_a_first_buy_is_recorded(self, session, account):
        # Forced here rather than left to its own group: the pairing CHECK
        # above makes the old code -- which created the lot with avg_cost=0
        # and nothing else -- unable to insert at all.
        from app.services.trades import record_trade

        record_trade(session, user_id=USER, ticker="NEWCO",
                     account_name=account.name, action="buy", shares=10,
                     price=25.0, trade_date=date(2026, 8, 17))

        lot = session.exec(select(Lot).where(Lot.ticker == "NEWCO")).one()
        assert lot.avg_cost == pytest.approx(25.0)
        # `recorded` -- this ledger's own weighted average, not a figure
        # anybody checked against a broker.
        assert lot.avg_cost_source == "recorded"


class TestTheSourceVocabulary:
    def test_a_fifth_value_is_refused(self, session, account):
        with pytest.raises(IntegrityError):
            _add(session, account, avg_cost=45.5937, avg_cost_source="guessed")

    @pytest.mark.parametrize("source", ["markdown", "recorded"])
    def test_the_undated_sources_are_accepted(self, session, account, source):
        _add(session, account, ticker_override=f"T{source}",
             avg_cost=45.5937, avg_cost_source=source)

    @pytest.mark.parametrize("source", ["broker_sheet", "computed_holdings"])
    def test_the_dated_sources_are_accepted(self, session, account, source):
        _add(session, account, ticker_override=f"T{source}", avg_cost=45.5937,
             avg_cost_source=source, avg_cost_as_of=date(2026, 8, 17))


class TestOnlyCheckedRowsCarryADate:
    def test_a_recorded_row_may_not_claim_a_checked_on_date(self, session, account):
        # The lie this constraint exists to prevent: a weighted average the
        # ledger computed itself, wearing a date that says somebody verified
        # it. Relying on record_trade to remember to clear the date is a
        # convention; this is a constraint.
        with pytest.raises(IntegrityError):
            _add(session, account, avg_cost=45.5937, avg_cost_source="recorded",
                 avg_cost_as_of=date(2026, 8, 17))

    def test_a_broker_sheet_row_must_have_one(self, session, account):
        with pytest.raises(IntegrityError):
            _add(session, account, avg_cost=45.5937,
                 avg_cost_source="broker_sheet")

    def test_a_null_source_may_not_smuggle_a_date_through(self, session, account):
        # THE three-valued-logic branch. Written as a bare
        # `avg_cost_source in (...) = (avg_cost_as_of is not null)` the left
        # side is NULL here, `NULL = false` is NULL, and a CHECK accepts
        # NULL -- so this row would go straight in. None of the other five
        # cases in this file can tell the two spellings apart.
        with pytest.raises(IntegrityError):
            _add(session, account, avg_cost_as_of=date(2026, 8, 17))


class TestBuyingIntoACheckedLotChangesItsSource:
    def test_a_buy_makes_a_broker_checked_lot_recorded_again(self, session, account):
        # The lie this prevents: record_trade blends the broker's figure with
        # a new purchase price, and the row goes on saying `broker_sheet` as
        # of a date when the number it labels no longer exists.
        from app.services.trades import record_trade

        _add(session, account, avg_cost=45.5937, avg_cost_source="broker_sheet",
             avg_cost_as_of=date(2026, 8, 17))

        record_trade(session, user_id=USER, ticker="EBAY",
                     account_name=account.name, action="buy", shares=100,
                     price=90.0, trade_date=date(2026, 8, 18))

        lot = session.exec(select(Lot).where(Lot.ticker == "EBAY")).one()
        assert lot.avg_cost != pytest.approx(45.5937)
        assert lot.avg_cost_source == "recorded"
        assert lot.avg_cost_as_of is None

    def test_a_sell_leaves_the_source_and_the_date_alone(self, session, account):
        # Only asserting that a buy changes them would pass an implementation
        # that changes them on every trade -- and that one erases the fact
        # that this lot's cost WAS checked, on a path that does not touch the
        # cost at all.
        from app.services.trades import record_trade

        _add(session, account, avg_cost=45.5937, avg_cost_source="broker_sheet",
             avg_cost_as_of=date(2026, 8, 17))

        record_trade(session, user_id=USER, ticker="EBAY",
                     account_name=account.name, action="sell", shares=100,
                     price=90.0, trade_date=date(2026, 8, 18))

        lot = session.exec(select(Lot).where(Lot.ticker == "EBAY")).one()
        assert lot.avg_cost == pytest.approx(45.5937)
        assert lot.avg_cost_source == "broker_sheet"
        assert lot.avg_cost_as_of == date(2026, 8, 17)
