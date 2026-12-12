"""The other half of the annual identity, and the check that it holds.

THE IDENTITY. For a securities-only portfolio (this app has no cash
account), value entering or leaving is exactly what was bought or sold:

    end value - start value = realized + unrealized + (purchases - sales)

It is ALGEBRAIC, not approximate. Walking the average-cost pool:

    pool_final = pool_start + buys - sum(unit * shares_sold)
    realized   = sales - sum(unit * shares_sold)
    unrealized = end - pool_final
    => realized + unrealized = end - pool_start - (buys - sales)

So a residual is zero whenever the replay is self-consistent, and the whole
value of checking it lies in the two sides being computed differently. The
flows are a SUM over the trade table; the ledger is a REPLAY of it. Same
input, different arithmetic -- sharing the input is deliberate (a date
filter that disagreed would manufacture a residual out of nothing), sharing
the arithmetic would make the check unable to fail.

FOUR TERMS, ONE LOT SET -- AND A SEPARATE SET FROM THE DISPLAYED ONES. A
holding with no price leaves the end value entirely, stays in the start
value and in the flows, and takes only its unrealized out of the ledger.
Four different pieces removed, so one lot losing a quote inflates the
residual by roughly its whole year-start value while every line of
arithmetic is correct. The exclusion has to reach the REALIZED term too: a
lot that sold part of itself and holds an unpriced remainder carries real
realised P&L.

But it must NOT reach `starting_value`, `realized` or `flow_net`. What a lot
was worth on January 1 does not depend on whether anybody fetched a quote
today, and narrowing a displayed figure by today's price coverage
contaminates a well-defined number with an unrelated gap. The first
implementation here narrowed them in place and eleven existing tests said
so. The reconciliation therefore carries its OWN terms -- reconcile_start,
reconcile_flow, reconcile_ledger -- which answer a different question ("how
much of January 1 is comparable to today") and never reach a screen.
"""

from datetime import date

import pytest
from sqlmodel import Session, SQLModel, create_engine

from app.models import (
    Account,
    AnnualBaseline,
    Lot,
    Price,
    TaxType,
    Trade,
    TradeAction,
)
from app.services.annual import annual_performance, net_flows

USER = "user-under-test"
JAN1 = date(2026, 1, 1)


@pytest.fixture()
def session():
    engine = create_engine("sqlite://")
    SQLModel.metadata.create_all(engine)
    with Session(engine) as s:
        yield s


def _account(session, name="ETRADE", tax_type=TaxType.taxable):
    a = Account(user_id=USER, name=name, tax_type=tax_type)
    session.add(a)
    session.commit()
    session.refresh(a)
    return a


def _lot(session, account, ticker, **kw):
    if kw.get("avg_cost") is not None:
        kw.setdefault("avg_cost_source", "markdown")
    lot = Lot(user_id=USER, account_id=account.id, ticker=ticker, **kw)
    session.add(lot)
    session.commit()
    session.refresh(lot)
    return lot


def _baseline(session, lot, shares, price):
    session.add(
        AnnualBaseline(
            user_id=USER,
            lot_id=lot.id,
            as_of_date=JAN1,
            shares=shares,
            price_per_share=price,
            source="jan1_statement",
        )
    )
    session.commit()


def _trade(session, lot, action, shares, price, day, **kw):
    t = Trade(
        lot_id=lot.id,
        action=TradeAction(action),
        shares=shares,
        price=price,
        trade_date=date.fromisoformat(day),
        **kw,
    )
    session.add(t)
    session.commit()
    session.refresh(t)
    return t


def _price(session, ticker, price, day="2026-08-13"):
    session.add(Price(ticker=ticker, as_of_date=date.fromisoformat(day), price=price))
    session.commit()


def _t(action, shares, price, day, *, fees=0.0, kind=None) -> Trade:
    """A trade with no lot behind it -- net_flows is pure and reads no rows."""
    return Trade(
        lot_id=None,
        action=TradeAction(action),
        shares=shares,
        price=price,
        fees=fees,
        trade_date=date.fromisoformat(day),
        kind=kind,
    )


class TestNetFlows:
    """Buys minus sales, split by whether the shares cost anything.

    Fee convention follows trades.py::_net_amount -- a buy costs gross PLUS
    fees, a sale returns gross MINUS fees -- so the difference is money the
    portfolio consumed.
    """

    def test_a_vest_and_a_cash_buy_are_reported_separately(self):
        flows = net_flows(
            [
                _t("buy", 10, 100.0, "2026-02-01"),
                _t("buy", 190, 93.61, "2026-03-17", kind="rsu_vest"),
                _t("sell", 5, 200.0, "2026-04-01"),
            ],
            as_of=JAN1,
        )

        # Cash out for the purchase, cash back from the sale.
        assert flows.cash == pytest.approx(10 * 100.0 - 5 * 200.0)
        assert flows.vested == pytest.approx(190 * 93.61)
        # And the two halves are the whole. In production the cash half is
        # negative and the vested half positive, so their sum reads, wrongly,
        # as "withdrew that much cash".
        assert flows.net == pytest.approx(flows.cash + flows.vested)

    def test_the_vested_part_is_zero_rather_than_absent_when_nothing_vested(self):
        flows = net_flows([_t("buy", 10, 100.0, "2026-02-01")], as_of=JAN1)

        # Not missing from the result. A field that disappears makes the
        # caller decide what its absence means, and "nothing vested" is a
        # fact worth stating.
        assert flows.vested == 0.0

    def test_a_buys_fees_are_money_out_and_a_sales_fees_are_not_money_back(self):
        flows = net_flows(
            [
                _t("buy", 10, 100.0, "2026-02-01", fees=3.0),
                _t("sell", 10, 100.0, "2026-04-01", fees=7.0),
            ],
            as_of=JAN1,
        )

        # Same gross both ways, so only the fees remain: 1003 out, 993 back.
        assert flows.net == pytest.approx(3.0 + 7.0)

    def test_trades_before_the_start_of_the_year_are_not_flows_of_this_year(self):
        flows = net_flows([_t("buy", 10, 100.0, "2025-12-31")], as_of=JAN1)

        assert flows.net == 0.0

    def test_a_trade_dated_on_the_first_day_is_inside_the_year(self):
        """The interval is CLOSED at as_of, matching the ledger replay.

        The replay uses `trade_date >= as_of`. Off by one here and a trade
        dated January 1 enters one side only -- producing a residual that
        looks exactly like the algorithmic disagreement this check exists to
        report.
        """
        flows = net_flows([_t("buy", 10, 100.0, "2026-01-01")], as_of=JAN1)

        assert flows.net == pytest.approx(1000.0)


class TestTheIdentityHolds:
    def test_a_plain_year_reconciles_to_zero(self, session):
        # Held 100 at 20 on Jan 1, bought 50 at 30, sold 40 at 35, now
        # holding 110 marked at 40. Every term is knowable, so the two
        # paths must agree exactly.
        acct = _account(session)
        lot = _lot(session, acct, "AAA", current_shares=110, avg_cost=20.0)
        _baseline(session, lot, 100, 20.0)
        _trade(session, lot, "buy", 50, 30.0, "2026-02-01")
        _trade(session, lot, "sell", 40, 35.0, "2026-03-01",
               cost_basis_per_share=20.0, cost_basis_source="replayed")
        _price(session, "AAA", 40.0)

        out = annual_performance(session, user_id=USER, as_of=JAN1)

        end = 110 * 40.0
        derived = end - out.reconcile_start - out.reconcile_flow
        assert derived == pytest.approx(out.reconcile_ledger)
        # Nothing is excluded here, so the reconciliation terms and the
        # displayed ones agree. They must be asserted apart anyway: a
        # fixture where they coincide cannot tell an implementation that
        # narrows the displayed figures from one that does not.
        assert out.reconcile_ledger == pytest.approx(out.total)

    def test_a_buys_fee_is_the_residual_because_the_pool_never_took_it(self, session):
        """The two paths disagree, and that is the point.

        cost_basis.py adds a purchase to the pool at qty * price with no
        fees; annual.py takes a sale's proceeds net of them. So a buy fee is
        money the flows counted and the ledger did not, and the residual is
        exactly that amount.

        This is NOT a defect to reconcile away here -- it is the thing the
        check exists to surface, and nobody would have known to look for it
        without one. If this test ever reads zero, the two paths have been
        merged and the check can no longer fail.
        """
        acct = _account(session)
        lot = _lot(session, acct, "AAA", current_shares=110, avg_cost=20.0)
        _baseline(session, lot, 100, 20.0)
        _trade(session, lot, "buy", 10, 30.0, "2026-02-01", fees=11.0)
        _price(session, "AAA", 40.0)

        out = annual_performance(session, user_id=USER, as_of=JAN1)

        end = 110 * 40.0
        residual = (end - out.reconcile_start - out.reconcile_flow) - out.reconcile_ledger
        assert residual == pytest.approx(-11.0)


class TestAHoldingWithNoPrice:
    def test_it_leaves_all_four_terms_and_is_counted(self, session):
        """The lot sold part of itself, so it has REAL realised P&L.

        A fixture with only a purchase cannot tell the two implementations
        apart: excluding a lot from the end value and the flows but leaving
        its realised in the ledger produces a residual of exactly that
        realised amount, and with no sale there is none to leave behind.
        """
        acct = _account(session)
        priced = _lot(session, acct, "AAA", current_shares=100, avg_cost=10.0)
        _baseline(session, priced, 100, 10.0)
        _price(session, "AAA", 12.0)

        dark = _lot(session, acct, "ZZZ", current_shares=60, avg_cost=20.0)
        _baseline(session, dark, 100, 20.0)
        _trade(session, dark, "sell", 40, 35.0, "2026-03-01",
               cost_basis_per_share=20.0, cost_basis_source="replayed")
        # No _price for ZZZ, and it still holds 60 shares.

        out = annual_performance(session, user_id=USER, as_of=JAN1)

        assert out.reconcile_excluded == 1
        end = 100 * 12.0  # only the priced lot has an end value
        residual = (
            end - out.reconcile_start - out.reconcile_flow
        ) - out.reconcile_ledger
        assert residual == pytest.approx(0.0)

    def test_the_displayed_figures_do_not_move_when_a_quote_goes_missing(
        self, session
    ):
        """The correction the first implementation needed.

        Narrowing `starting_value` in place made this fixture report a
        year-start value of zero -- and eleven tests in test_annual_taxable
        went red saying the same thing. January 1 is knowable whatever
        today's price coverage looks like.

        Asserted on the SAME fixture as the test above, which is the only
        way to see the two sets come apart: `reconcile_start` drops the dark
        lot and `starting_value` keeps it.
        """
        acct = _account(session)
        priced = _lot(session, acct, "AAA", current_shares=100, avg_cost=10.0)
        _baseline(session, priced, 100, 10.0)
        _price(session, "AAA", 12.0)

        dark = _lot(session, acct, "ZZZ", current_shares=60, avg_cost=20.0)
        _baseline(session, dark, 100, 20.0)
        _trade(session, dark, "sell", 40, 35.0, "2026-03-01",
               cost_basis_per_share=20.0, cost_basis_source="replayed")

        out = annual_performance(session, user_id=USER, as_of=JAN1)

        # Both lots were worth something on January 1, and both still are.
        assert out.starting_value == pytest.approx(100 * 10.0 + 100 * 20.0)
        # The dark lot really did realise 40 * 15, and it is real money.
        assert out.realized == pytest.approx(40 * (35.0 - 20.0))
        # The reconciliation set is the narrower one, and only it.
        assert out.reconcile_start == pytest.approx(100 * 10.0)
        assert out.reconcile_ledger != pytest.approx(out.total)

    def test_a_lot_sold_down_to_nothing_is_not_excluded(self, session):
        """Zero shares and no quote is not a missing price.

        Its end value is genuinely zero, and its realised gain is real.
        Excluding it would drop a real number from the total.
        """
        acct = _account(session)
        lot = _lot(session, acct, "AAA", current_shares=0, avg_cost=20.0)
        _baseline(session, lot, 100, 20.0)
        _trade(session, lot, "sell", 100, 30.0, "2026-03-01",
               cost_basis_per_share=20.0, cost_basis_source="replayed")

        out = annual_performance(session, user_id=USER, as_of=JAN1)

        assert out.reconcile_excluded == 0
        assert out.realized == pytest.approx(100 * 10.0)


class TestALotWithNoAcquisitionBasisCannotHaveSales:
    """Why the identity is safe from the one gap that would break it.

    A review read `if not has_acquisition: continue` and saw a leak: the
    lot's sales are already in the flows by then, while its realised never
    reaches the ledger, so the residual would equal the proceeds -- a data
    gap wearing the costume of an algorithmic disagreement. The reading of
    the code is right. The STATE IS UNREACHABLE, and these two tests are why:

      * a baseline cannot record zero shares, so any lot that has one has
        `opening_shares > 0` and therefore an acquisition basis;
      * a lot with no baseline that sold shares necessarily held them on
        January 1, and BaselineMissing refuses the whole answer first.

    So `without_basis += len(sells)` can only run with `sells` empty. The
    exclusion in the service covers the case anyway -- it costs nothing and
    the rule reads coherently as "a lot the ledger cannot speak about leaves
    the identity" -- but it is NOT what keeps the residual honest today.
    These are. Relax either one and they go red, which is the only warning
    anyone will get that the leak has become reachable.
    """

    def test_a_baseline_cannot_record_zero_shares(self, session):
        from sqlalchemy.exc import IntegrityError

        acct = _account(session)
        lot = _lot(session, acct, "ZZZ", current_shares=0, avg_cost=None)

        # A POSITIVE price, deliberately. The first version passed 0.0 for
        # both and was refused by `annual_baselines_price_positive` instead
        # -- so relaxing the shares constraint left it green, and the test
        # name promised something no assertion covered. Only the share count
        # can reject this row.
        with pytest.raises(IntegrityError):
            _baseline(session, lot, 0, 20.0)
        session.rollback()

    def test_a_sale_with_no_baseline_refuses_the_whole_answer(self, session):
        from app.services.annual import BaselineMissing

        acct = _account(session)
        orphan = _lot(session, acct, "ZZZ", current_shares=0, avg_cost=None)
        _trade(session, orphan, "sell", 40, 35.0, "2026-03-01")

        # Not "its sales are skipped" -- the endpoint answers 409 and no
        # figure is published at all. Selling 40 while holding 0 now means
        # 40 were held on January 1, whatever the absent baseline implies.
        with pytest.raises(BaselineMissing):
            annual_performance(session, user_id=USER, as_of=JAN1)
