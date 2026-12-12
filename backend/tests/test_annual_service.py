"""Annual performance: what this year did, measured from the year-start mark.

The test that matters here is the last one, and it is worth saying why up
front. Today `trades.cost_basis_per_share` happens to hold an annual basis
for almost every lot — the twelve carried-in positions were imported with a
year-start mark standing in for an acquisition cost, and everything else was
opened during the year, so the two coincide. An implementation that simply
reads that column is therefore CORRECT on nearly all of this data, and every
ordinary test below passes against it.

It stops being correct as acquisition costs arrive: EBAY's five sales are
already on the broker's figures, and next year's import moves the rest. So
the only test that can tell a right implementation from a lucky one rewrites
every cost column and asserts the annual figures do not move.
"""

from datetime import date

import pytest
from sqlmodel import Session, SQLModel, create_engine, select

from app.models import (
    Account,
    AnnualBaseline,
    Lot,
    LotStatus,
    Price,
    TaxType,
    Trade,
    TradeAction,
)
from app.services.annual import annual_performance

USER = "user-under-test"
JAN1 = date(2026, 1, 1)


@pytest.fixture()
def session():
    engine = create_engine("sqlite://")
    SQLModel.metadata.create_all(engine)
    with Session(engine) as s:
        yield s


def _account(session, name="E*TRADE", tax_type=TaxType.taxable):
    a = Account(user_id=USER, name=name, tax_type=tax_type)
    session.add(a)
    session.commit()
    session.refresh(a)
    return a


def _lot(session, account, ticker, **kw):
    # A cost with no stated origin cannot be stored (0010 pairs the two),
    # and these fixtures predate the column, so they are markdown-era values.
    if kw.get("avg_cost") is not None:
        kw.setdefault("avg_cost_source", "markdown")
    lot = Lot(user_id=USER, account_id=account.id, ticker=ticker, **kw)
    session.add(lot)
    session.commit()
    session.refresh(lot)
    return lot


def _baseline(session, lot, shares, price):
    session.add(AnnualBaseline(user_id=USER, lot_id=lot.id, as_of_date=JAN1,
                               shares=shares, price_per_share=price,
                               source="jan1_statement"))
    session.commit()


def _trade(session, lot, action, shares, price, day, **kw):
    t = Trade(lot_id=lot.id, action=TradeAction(action), shares=shares, price=price,
              trade_date=date.fromisoformat(day), **kw)
    session.add(t)
    session.commit()
    session.refresh(t)
    return t


def _price(session, ticker, price, day="2026-08-13"):
    session.add(Price(ticker=ticker, as_of_date=date.fromisoformat(day), price=price))
    session.commit()


def _carried_in_and_partly_sold(session):
    """Held 100 at 20 on Jan 1, sold 40 at 30. Annual realised = 40 * 10."""
    acct = _account(session)
    lot = _lot(session, acct, "AAA", current_shares=60, avg_cost=20.0)
    _baseline(session, lot, 100, 20.0)
    _trade(session, lot, "sell", 40, 30.0, "2026-03-01",
           cost_basis_per_share=20.0, cost_basis_source="replayed")
    _price(session, "AAA", 35.0)
    return lot


class TestAnnualRealized:
    def test_a_carried_in_position_is_measured_from_the_year_start_mark(self, session):
        _carried_in_and_partly_sold(session)
        out = annual_performance(session, user_id=USER, as_of=JAN1)
        assert out.realized == pytest.approx(40 * (30.0 - 20.0))

    def test_fees_come_off_the_proceeds(self, session):
        acct = _account(session)
        lot = _lot(session, acct, "AAA", current_shares=60, avg_cost=20.0)
        _baseline(session, lot, 100, 20.0)
        _trade(session, lot, "sell", 40, 30.0, "2026-03-01", fees=7.0,
               cost_basis_per_share=20.0, cost_basis_source="replayed")
        _price(session, "AAA", 35.0)
        out = annual_performance(session, user_id=USER, as_of=JAN1)
        assert out.realized == pytest.approx(40 * 10.0 - 7.0)

    def test_a_position_opened_this_year_is_measured_from_its_purchase(self, session):
        # No baseline row: it did not exist at the start of the year, so the
        # year's gain on it starts at what it cost.
        acct = _account(session, name="RH")
        lot = _lot(session, acct, "BBB", current_shares=5, avg_cost=10.0)
        _trade(session, lot, "buy", 10, 10.0, "2026-02-01")
        _trade(session, lot, "sell", 5, 18.0, "2026-04-01",
               cost_basis_per_share=10.0, cost_basis_source="replayed")
        _price(session, "BBB", 20.0)
        out = annual_performance(session, user_id=USER, as_of=JAN1)
        assert out.realized == pytest.approx(5 * (18.0 - 10.0))

    def test_a_mid_year_purchase_re_weights_the_basis_a_later_sale_sees(self, session):
        # Average cost: 100 carried in at 20, then 100 bought at 40, so a
        # sale after that is measured against 30 rather than against either.
        acct = _account(session)
        lot = _lot(session, acct, "AAA", current_shares=150, avg_cost=30.0)
        _baseline(session, lot, 100, 20.0)
        _trade(session, lot, "buy", 100, 40.0, "2026-02-01")
        _trade(session, lot, "sell", 50, 50.0, "2026-03-01",
               cost_basis_per_share=30.0, cost_basis_source="replayed")
        _price(session, "AAA", 60.0)
        out = annual_performance(session, user_id=USER, as_of=JAN1)
        assert out.realized == pytest.approx(50 * (50.0 - 30.0))


class TestEmptiedPositions:
    def test_a_position_held_at_the_start_and_fully_sold_still_counts(self, session):
        # It is not in the positions table any more. Iterating current
        # holdings would miss it, and the total would still look reasonable.
        acct = _account(session)
        lot = _lot(session, acct, "GONE", current_shares=0, avg_cost=None,
                   status=LotStatus.closed)
        _baseline(session, lot, 50, 10.0)
        _trade(session, lot, "sell", 50, 25.0, "2026-06-01",
               cost_basis_per_share=10.0, cost_basis_source="replayed")
        out = annual_performance(session, user_id=USER, as_of=JAN1)
        assert out.realized == pytest.approx(50 * 15.0)

    def test_removing_it_reduces_the_total_by_exactly_its_own_amount(self, session):
        _carried_in_and_partly_sold(session)
        before = annual_performance(session, user_id=USER, as_of=JAN1).realized

        acct2 = _account(session, name="RH")
        gone = _lot(session, acct2, "GONE", current_shares=0, avg_cost=None,
                    status=LotStatus.closed)
        _baseline(session, gone, 50, 10.0)
        sale = _trade(session, gone, "sell", 50, 25.0, "2026-06-01",
                      cost_basis_per_share=10.0, cost_basis_source="replayed")
        with_it = annual_performance(session, user_id=USER, as_of=JAN1).realized
        assert with_it == pytest.approx(before + 50 * 15.0)


class TestAnnualUnrealized:
    def test_a_carried_in_holding_is_measured_from_the_year_start_mark(self, session):
        _carried_in_and_partly_sold(session)  # 60 left, mark 20, price 35
        out = annual_performance(session, user_id=USER, as_of=JAN1)
        assert out.unrealized == pytest.approx(60 * (35.0 - 20.0))

    def test_a_holding_opened_this_year_is_measured_from_its_purchase(self, session):
        acct = _account(session, name="RH")
        lot = _lot(session, acct, "BBB", current_shares=10, avg_cost=10.0)
        _trade(session, lot, "buy", 10, 10.0, "2026-02-01")
        _price(session, "BBB", 14.0)
        out = annual_performance(session, user_id=USER, as_of=JAN1)
        assert out.unrealized == pytest.approx(10 * 4.0)

    def test_the_total_is_realised_plus_unrealised(self, session):
        _carried_in_and_partly_sold(session)
        out = annual_performance(session, user_id=USER, as_of=JAN1)
        assert out.total == pytest.approx(out.realized + out.unrealized)

    def test_the_year_start_total_value_is_reported(self, session):
        # It stands in for the percentage this card deliberately does not
        # show: without a denominator on the card, the reader needs the
        # number to form their own ratio.
        _carried_in_and_partly_sold(session)
        out = annual_performance(session, user_id=USER, as_of=JAN1)
        assert out.starting_value == pytest.approx(100 * 20.0)


class TestMissingCostIsNotZero:
    def test_selling_shares_the_ledger_never_bought_means_it_held_them_at_the_start(
        self, session
    ):
        # DIS | Chase in production: sells 40.6873 shares with no purchase
        # behind them. It cannot have sold what it never held, so it held
        # them on Jan 1 — and with no baseline there is no mark to measure
        # the year against, so the aggregation refuses rather than measuring
        # from zero.
        #
        # This used to fall into "excluded from the total, disclosed as
        # missing". That category is unreachable under the corrected
        # criterion: a sale is either derivable or the whole answer is
        # withheld.
        from app.services.annual import BaselineMissing

        acct = _account(session, name="Chase")
        lot = _lot(session, acct, "DIS", current_shares=0, avg_cost=None,
                   status=LotStatus.closed)
        _trade(session, lot, "sell", 10, 90.0, "2026-04-01")
        with pytest.raises(BaselineMissing, match="DIS"):
            annual_performance(session, user_id=USER, as_of=JAN1)


class TestIndependenceFromAcquisitionCost:
    def test_rewriting_every_cost_column_leaves_the_annual_figures_alone(self, session):
        # THE test. Today cost_basis_per_share happens to hold an annual
        # basis for most lots, so an implementation that reads it is correct
        # on all the cases above. It stops being correct as acquisition costs
        # arrive -- EBAY is already on the broker's figures and the rest
        # follow next year. Only this rewrite can tell the two apart.
        lot = _carried_in_and_partly_sold(session)
        before = annual_performance(session, user_id=USER, as_of=JAN1)

        lot.avg_cost = 999.0
        session.add(lot)
        for t in session.exec(select(Trade)).all():
            if t.cost_basis_per_share is not None:
                t.cost_basis_per_share = 999.0
                t.cost_basis_source = "broker_gl"
                # Required by the pair added in 0009: a figure said to come
                # off a broker statement has to say whose.
                t.cost_basis_broker = "etrade"
                session.add(t)
        session.commit()

        after = annual_performance(session, user_id=USER, as_of=JAN1)
        assert after.realized == pytest.approx(before.realized)
        assert after.unrealized == pytest.approx(before.unrealized)
        assert after.total == pytest.approx(before.total)
        assert after.starting_value == pytest.approx(before.starting_value)


class TestTheLedgerStartsAtTheBaselineDate:
    def test_a_trade_before_the_baseline_date_is_not_replayed_again(self, session):
        # The baseline IS the position on Jan 1, so everything that built it
        # is already counted. Replaying a 2025 purchase on top dilutes the
        # unit cost the year's sales are measured against -- here from 20 to
        # 16.67, which reports 666.67 of gain where 500 happened. Seven such
        # trades exist in the real data.
        acct = _account(session)
        lot = _lot(session, acct, "AAA", opening_shares=100,
                   opening_cost_per_share=20.0, opening_date=JAN1,
                   current_shares=50, avg_cost=20.0)
        _baseline(session, lot, 100, 20.0)
        _trade(session, lot, "buy", 50, 10.0, "2025-12-15")
        _trade(session, lot, "sell", 50, 30.0, "2026-03-01",
               cost_basis_per_share=20.0, cost_basis_source="replayed")
        _price(session, "AAA", 40.0)
        out = annual_performance(session, user_id=USER, as_of=JAN1)
        assert out.realized == pytest.approx(50 * (30.0 - 20.0))

    def test_a_lot_holding_shares_from_before_the_year_with_no_baseline_is_refused(self, session):
        # The other half of the same fix. Filtering the ledger to the year
        # without this would silently start such a lot from zero shares at
        # zero cost, and report its entire history as this year's gain.
        from app.services.annual import BaselineMissing

        acct = _account(session, name="RH")
        lot = _lot(session, acct, "OLD", current_shares=10, avg_cost=5.0)
        _trade(session, lot, "buy", 10, 5.0, "2025-06-01")
        with pytest.raises(BaselineMissing, match="OLD"):
            annual_performance(session, user_id=USER, as_of=JAN1)

    def test_a_lot_whose_pre_year_trades_net_to_nothing_needs_no_baseline(self, session):
        # Bought and fully sold before the year began: it held nothing on
        # Jan 1, so there is nothing to mark and this is not a gap.
        acct = _account(session, name="RH")
        lot = _lot(session, acct, "OLD", current_shares=0, avg_cost=None,
                   status=LotStatus.closed)
        _trade(session, lot, "buy", 10, 5.0, "2025-06-01")
        _trade(session, lot, "sell", 10, 9.0, "2025-08-01",
               cost_basis_per_share=5.0, cost_basis_source="replayed")
        out = annual_performance(session, user_id=USER, as_of=JAN1)
        assert out.realized == pytest.approx(0.0), "that sale was last year"


class TestSharesHeldAtTheStartAreDerivedFromInYearTradesOnly:
    def test_a_lot_whose_ledger_cannot_account_for_its_holding_is_refused(self, session):
        # ARKG | Chase, found on the production data. Every one of its trades
        # is dated this year, and they net to less than it currently holds —
        # so 0.6074 shares were there on Jan 1 and nothing recorded them.
        #
        # Two wrong criteria both pass this lot:
        #   sum of PRE-year trades        -> 0, because there are none
        #   lot.opening_shares            -> 0, because it was never written
        # and the aggregation then measures the whole year from zero, which
        # counts the position's entire value as this year's gain.
        #
        # The right one is current_shares minus the IN-year trades.
        from app.services.annual import BaselineMissing

        acct = _account(session, name="Chase")
        lot = _lot(session, acct, "ARKG", current_shares=10.6074, avg_cost=30.0)
        _trade(session, lot, "buy", 10.0, 30.0, "2026-02-01")
        with pytest.raises(BaselineMissing, match="ARKG"):
            annual_performance(session, user_id=USER, as_of=JAN1)

    def test_a_lot_whose_in_year_ledger_fully_accounts_for_it_needs_no_baseline(self, session):
        # The other branch: bought this year, holds exactly what it bought.
        acct = _account(session, name="Chase")
        lot = _lot(session, acct, "OKLO", current_shares=25.0, avg_cost=61.0)
        _trade(session, lot, "buy", 25.0, 61.0, "2026-02-10")
        _price(session, "OKLO", 88.0)
        out = annual_performance(session, user_id=USER, as_of=JAN1)
        assert out.unrealized == pytest.approx(25.0 * (88.0 - 61.0))


class TestQueryCount:
    def test_the_statement_count_does_not_grow_with_the_number_of_lots(self, session):
        # Counted, not timed. Every round trip costs under a millisecond
        # against sqlite and docker, so timing here proves nothing; against
        # the hosted database it is tens of milliseconds each.
        from sqlalchemy import event

        def count_for(n):
            engine = create_engine("sqlite://")
            SQLModel.metadata.create_all(engine)
            with Session(engine) as s:
                acct = Account(user_id=USER, name="E*TRADE", tax_type=TaxType.taxable)
                s.add(acct)
                s.commit()
                s.refresh(acct)
                for i in range(n):
                    lot = Lot(user_id=USER, account_id=acct.id, ticker=f"T{i}",
                              current_shares=10, avg_cost=5.0, avg_cost_source="markdown")
                    s.add(lot)
                    s.commit()
                    s.refresh(lot)
                    s.add(AnnualBaseline(user_id=USER, lot_id=lot.id, as_of_date=JAN1,
                                         shares=10, price_per_share=5.0,
                                         source="jan1_statement"))
                    s.add(Price(ticker=f"T{i}", as_of_date=date(2026, 8, 13), price=7.0))
                    s.commit()

                seen = []
                def before_exec(conn, cursor, statement, params, context, many):
                    if statement.lstrip().upper().startswith("SELECT"):
                        seen.append(statement)

                event.listen(engine, "before_cursor_execute", before_exec)
                try:
                    annual_performance(s, user_id=USER, as_of=JAN1)
                finally:
                    event.remove(engine, "before_cursor_execute", before_exec)
                return len(seen)

        assert count_for(5) == count_for(50)
