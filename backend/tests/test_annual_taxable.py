"""The taxable slice of the year, and what it is honest about.

Two counts travel with the figure, and both are computed live rather than
written down:

  * sales whose basis is a year-start mark rather than an acquisition cost.
    They are in the total and they are not tax figures.
  * sales with no cost record at all. They are NOT in the total, and their
    absence is invisible unless it is stated.

The second is queried straight out of `trades`. The backfill's report
sections are per lot: a lot whose ledger does not reconcile is reported
whole, and the sales inside it never appear as individual lines. A count
taken from that report is short by an amount that looks like nothing.
"""

from datetime import date

import pytest
from sqlmodel import Session, SQLModel, create_engine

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


def _account(session, name, tax_type):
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


def _sell(session, lot, shares, price, day, **kw):
    t = Trade(lot_id=lot.id, action=TradeAction.sell, shares=shares, price=price,
              trade_date=date.fromisoformat(day), **kw)
    session.add(t)
    session.commit()
    session.refresh(t)
    return t


def _carried_in(session, account, ticker="AAA", left=60):
    lot = _lot(session, account, ticker, opening_shares=100,
               opening_cost_per_share=20.0, opening_date=JAN1,
               current_shares=left, avg_cost=20.0)
    _baseline(session, lot, 100, 20.0)
    return lot


class TestTheTaxableFigureUsesTheAcquisitionBasis:
    """The taxable card answers a different question from the annual one.

    "How much did this year gain" measures from the year-start mark. "How
    much has been realised for tax" measures from what the shares cost. They
    were the same number on every position until the broker's figures landed
    on EBAY, and the card's own disclosure -- "on a year-start mark rather
    than an acquisition cost" -- only makes sense for the second.

    So this is the one place allowed to read cost_basis_per_share as an
    amount. The annual figures still may not, and the probe below holds both
    halves at once.
    """

    def test_the_taxable_total_is_measured_from_the_recorded_cost(self, session):
        etrade = _account(session, "E*TRADE", TaxType.taxable)
        lot = _carried_in(session, etrade)  # mark 20
        _sell(session, lot, 40, 30.0, "2026-03-01",
              cost_basis_per_share=12.0, cost_basis_source="broker_gl",
              cost_basis_broker="etrade")
        out = annual_performance(session, user_id=USER, as_of=JAN1)
        assert out.taxable_realized == pytest.approx(40 * (30.0 - 12.0))

    def test_and_therefore_differs_from_the_annual_figure(self, session):
        # The two must be able to disagree. While they agreed, nothing could
        # tell a card on the wrong basis from a card on the right one.
        etrade = _account(session, "E*TRADE", TaxType.taxable)
        lot = _carried_in(session, etrade)
        _sell(session, lot, 40, 30.0, "2026-03-01",
              cost_basis_per_share=12.0, cost_basis_source="broker_gl",
              cost_basis_broker="etrade")
        out = annual_performance(session, user_id=USER, as_of=JAN1)
        assert out.realized == pytest.approx(40 * (30.0 - 20.0))
        assert out.taxable_realized != pytest.approx(out.realized)

    def test_a_sale_with_no_recorded_cost_is_left_out_and_counted(self, session):
        # Opposite of the annual rule, deliberately. The annual basis is
        # derivable from the mark; a tax basis is not derivable from
        # anything, and NULL here means "nobody knows".
        etrade = _account(session, "E*TRADE", TaxType.taxable)
        lot = _carried_in(session, etrade)
        _sell(session, lot, 40, 30.0, "2026-03-01")  # no cost recorded
        out = annual_performance(session, user_id=USER, as_of=JAN1)
        assert out.taxable_realized == pytest.approx(0.0)
        assert out.taxable_sales_counted == 0
        assert out.taxable_sales_without_basis == 1
        # ...while the year still counts it, from the mark.
        assert out.realized == pytest.approx(40 * (30.0 - 20.0))

    def test_rewriting_the_cost_column_moves_the_tax_figure_but_not_the_year(self, session):
        # Both halves in one place. The first is D7 and must never break.
        # The second is this group: if rewriting costs leaves the taxable
        # total alone, it is still on the wrong basis.
        etrade = _account(session, "E*TRADE", TaxType.taxable)
        lot = _carried_in(session, etrade)
        sale = _sell(session, lot, 40, 30.0, "2026-03-01",
                     cost_basis_per_share=12.0, cost_basis_source="broker_gl",
              cost_basis_broker="etrade")
        before = annual_performance(session, user_id=USER, as_of=JAN1)

        sale.cost_basis_per_share = 5.0
        session.add(sale)
        session.commit()
        after = annual_performance(session, user_id=USER, as_of=JAN1)

        assert after.realized == pytest.approx(before.realized)
        assert after.unrealized == pytest.approx(before.unrealized)
        assert after.total == pytest.approx(before.total)
        assert after.taxable_realized == pytest.approx(40 * (30.0 - 5.0))
        assert after.taxable_realized != pytest.approx(before.taxable_realized)


class TestTaxableIsolation:
    def test_a_gain_in_a_tax_free_account_does_not_reach_the_taxable_total(self, session):
        roth = _account(session, "Roth IRA", TaxType.tax_free)
        lot = _carried_in(session, roth)
        _sell(session, lot, 40, 30.0, "2026-03-01",
              cost_basis_per_share=20.0, cost_basis_source="replayed")
        out = annual_performance(session, user_id=USER, as_of=JAN1)
        assert out.taxable_realized == pytest.approx(0.0)

    def test_the_same_gain_does_reach_the_all_accounts_total(self, session):
        # The other branch. Without it, a taxable figure that is always zero
        # passes the test above.
        roth = _account(session, "Roth IRA", TaxType.tax_free)
        lot = _carried_in(session, roth)
        _sell(session, lot, 40, 30.0, "2026-03-01",
              cost_basis_per_share=20.0, cost_basis_source="replayed")
        out = annual_performance(session, user_id=USER, as_of=JAN1)
        assert out.realized == pytest.approx(40 * 10.0)

    def test_a_taxable_gain_reaches_both(self, session):
        etrade = _account(session, "E*TRADE", TaxType.taxable)
        lot = _carried_in(session, etrade)
        _sell(session, lot, 40, 30.0, "2026-03-01",
              cost_basis_per_share=20.0, cost_basis_source="replayed")
        out = annual_performance(session, user_id=USER, as_of=JAN1)
        assert out.taxable_realized == pytest.approx(40 * 10.0)
        assert out.realized == pytest.approx(40 * 10.0)

    def test_losses_net_against_gains(self, session):
        etrade = _account(session, "E*TRADE", TaxType.taxable)
        winner = _carried_in(session, etrade, "AAA")
        loser = _carried_in(session, etrade, "BBB")
        _sell(session, winner, 40, 30.0, "2026-03-01",
              cost_basis_per_share=20.0, cost_basis_source="replayed")
        _sell(session, loser, 40, 15.0, "2026-04-01",
              cost_basis_per_share=20.0, cost_basis_source="replayed")
        out = annual_performance(session, user_id=USER, as_of=JAN1)
        assert out.taxable_realized == pytest.approx(40 * 10.0 + 40 * -5.0)


class TestNonAcquisitionBasisCount:
    def test_a_replayed_sale_on_a_carried_in_lot_counts(self, session):
        # Its replay started from the year-start mark, so whatever ended up
        # in the column is not an acquisition cost.
        etrade = _account(session, "E*TRADE", TaxType.taxable)
        lot = _carried_in(session, etrade)
        _sell(session, lot, 40, 30.0, "2026-03-01",
              cost_basis_per_share=20.0, cost_basis_source="replayed")
        out = annual_performance(session, user_id=USER, as_of=JAN1)
        assert out.taxable_non_acquisition_basis == 1

    def test_a_brokers_figure_does_not_count(self, session):
        # broker_gl is the tax document. That is the whole reason it is a
        # separate value from 'imported'.
        etrade = _account(session, "E*TRADE", TaxType.taxable)
        lot = _carried_in(session, etrade)
        _sell(session, lot, 40, 30.0, "2026-03-01",
              cost_basis_per_share=13.5, cost_basis_source="broker_gl",
              cost_basis_broker="etrade")
        out = annual_performance(session, user_id=USER, as_of=JAN1)
        assert out.taxable_non_acquisition_basis == 0

    def test_a_replayed_sale_on_a_lot_opened_this_year_does_not_count(self, session):
        # Its replay started from a real purchase, so the figure IS an
        # acquisition cost.
        etrade = _account(session, "E*TRADE", TaxType.taxable)
        lot = _lot(session, etrade, "CCC", current_shares=5, avg_cost=10.0)
        session.add(Trade(lot_id=lot.id, action=TradeAction.buy, shares=10,
                          price=10.0, trade_date=date(2026, 2, 1)))
        session.commit()
        _sell(session, lot, 5, 18.0, "2026-04-01",
              cost_basis_per_share=10.0, cost_basis_source="replayed")
        out = annual_performance(session, user_id=USER, as_of=JAN1)
        assert out.taxable_non_acquisition_basis == 0

    def test_a_tax_free_account_does_not_contribute_to_the_count(self, session):
        roth = _account(session, "Roth IRA", TaxType.tax_free)
        lot = _carried_in(session, roth)
        _sell(session, lot, 40, 30.0, "2026-03-01",
              cost_basis_per_share=20.0, cost_basis_source="replayed")
        out = annual_performance(session, user_id=USER, as_of=JAN1)
        assert out.taxable_non_acquisition_basis == 0


class TestBaselineAndPurchaseTogether:
    def test_a_carried_in_lot_bought_into_during_the_year_still_counts_as_non_acquisition(
        self, session
    ):
        # The remaining combination: baseline present AND a purchase during
        # the year. The blended basis is still anchored on the year-start
        # mark, so the sale is not on an acquisition cost and the disclosure
        # has to say so. Realised was covered elsewhere; the counts were not.
        etrade = _account(session, "E*TRADE", TaxType.taxable)
        lot = _lot(session, etrade, "AAA", opening_shares=100,
                   opening_cost_per_share=20.0, opening_date=JAN1,
                   current_shares=150, avg_cost=30.0)
        _baseline(session, lot, 100, 20.0)
        session.add(Trade(lot_id=lot.id, action=TradeAction.buy, shares=100,
                          price=40.0, trade_date=date(2026, 2, 1)))
        session.commit()
        _sell(session, lot, 50, 50.0, "2026-03-01",
              cost_basis_per_share=30.0, cost_basis_source="replayed")
        out = annual_performance(session, user_id=USER, as_of=JAN1)
        assert out.taxable_non_acquisition_basis == 1
        assert out.taxable_sales_without_basis == 0
        assert out.taxable_realized == pytest.approx(50 * (50.0 - 30.0))


class TestMissingBasisCount:
    def test_a_sale_with_nothing_behind_it_withholds_the_answer(self, session):
        # It sold shares no purchase accounts for, so it held them on Jan 1,
        # and with no baseline there is no mark. Refusing beats publishing a
        # total that silently leaves it out.
        from app.services.annual import BaselineMissing

        chase = _account(session, "Chase", TaxType.taxable)
        lot = _lot(session, chase, "ARKG", current_shares=0, avg_cost=None,
                   status=LotStatus.closed)
        _sell(session, lot, 10, 90.0, "2026-04-01")
        with pytest.raises(BaselineMissing, match="ARKG"):
            annual_performance(session, user_id=USER, as_of=JAN1)

    def test_a_null_basis_sale_on_a_carried_in_lot_is_counted_and_included(self, session):
        # Nothing recorded what these shares cost to acquire, but the year
        # KNOWS what they were worth on Jan 1, so the annual figure is
        # computable and excluding it would understate the year by a whole
        # sale. It belongs to the other disclosure -- basis present, not an
        # acquisition cost.
        #
        # Excluding it BECAUSE cost_basis_per_share is NULL would also make
        # the annual number depend on that column, which the first spec
        # requirement forbids and its probe would catch.
        etrade = _account(session, "E*TRADE", TaxType.taxable)
        lot = _carried_in(session, etrade)
        _sell(session, lot, 40, 30.0, "2026-03-01")  # no cost basis recorded
        out = annual_performance(session, user_id=USER, as_of=JAN1)
        assert out.realized == pytest.approx(40 * (30.0 - 20.0))
        assert out.taxable_realized == pytest.approx(0.0)
        assert out.taxable_sales_without_basis == 1
        assert out.taxable_non_acquisition_basis == 0

    def test_the_refusal_does_not_care_which_account_it_is(self, session):
        # A tax-free account is still part of the all-accounts figure, so an
        # unmeasurable lot there withholds the answer just the same.
        from app.services.annual import BaselineMissing

        roth = _account(session, "Roth IRA", TaxType.tax_free)
        lot = _lot(session, roth, "FNCMX", current_shares=0, avg_cost=None,
                   status=LotStatus.closed)
        _sell(session, lot, 10, 90.0, "2026-04-01")
        with pytest.raises(BaselineMissing, match="FNCMX"):
            annual_performance(session, user_id=USER, as_of=JAN1)

    def test_a_lot_holding_far_more_than_its_ledger_explains_is_refused(self, session):
        # Holds 999 having bought 10 and sold 5, so it held 994 on Jan 1 that
        # nothing recorded. The backfill reports such a lot as a defect; the
        # aggregation cannot measure it at all.
        from app.services.annual import BaselineMissing

        chase = _account(session, "Chase", TaxType.taxable)
        lot = _lot(session, chase, "DIS", current_shares=999.0, avg_cost=50.0)
        session.add(Trade(lot_id=lot.id, action=TradeAction.buy, shares=10,
                          price=50.0, trade_date=date(2026, 1, 5)))
        session.commit()
        _sell(session, lot, 5, 90.0, "2026-04-01")
        with pytest.raises(BaselineMissing, match="DIS"):
            annual_performance(session, user_id=USER, as_of=JAN1)


class TestEmptySumIsNotZero:
    def test_no_taxable_sales_reports_a_count_of_zero(self, session):
        # $0.00 cannot say whether the year netted to nothing or whether
        # there was nothing to net. The count can, and the card renders a
        # dash rather than a figure when it is zero.
        etrade = _account(session, "E*TRADE", TaxType.taxable)
        _carried_in(session, etrade)  # held, never sold
        out = annual_performance(session, user_id=USER, as_of=JAN1)
        assert out.taxable_realized == pytest.approx(0.0)
        assert out.taxable_sales_counted == 0

    def test_sales_that_net_to_zero_are_still_counted(self, session):
        # The other branch, and the one the count exists to separate: a real
        # zero, made of two sales that cancel.
        etrade = _account(session, "E*TRADE", TaxType.taxable)
        win = _carried_in(session, etrade, "AAA")
        lose = _carried_in(session, etrade, "BBB")
        _sell(session, win, 40, 30.0, "2026-03-01",
              cost_basis_per_share=20.0, cost_basis_source="replayed")
        _sell(session, lose, 40, 10.0, "2026-04-01",
              cost_basis_per_share=20.0, cost_basis_source="replayed")
        out = annual_performance(session, user_id=USER, as_of=JAN1)
        assert out.taxable_realized == pytest.approx(0.0)
        assert out.taxable_sales_counted == 2


class TestNoPercentage:
    def test_the_result_carries_no_rate_of_return(self, session):
        etrade = _account(session, "E*TRADE", TaxType.taxable)
        _carried_in(session, etrade)
        out = annual_performance(session, user_id=USER, as_of=JAN1)
        fields = set(vars(out)) if hasattr(out, "__dict__") else set(out.__dataclass_fields__)
        assert not any("pct" in f or "percent" in f or "rate" in f for f in fields)
        assert out.starting_value == pytest.approx(100 * 20.0)
