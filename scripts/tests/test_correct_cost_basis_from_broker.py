"""Applying the broker's acquisition cost to the sales it covers.

Two assertions here exist because of specific failures this repo has had:

  * the report has to be produced BEFORE commit, observed as an ORDER in one
    interleaved log rather than as "both happened";

  * a broker row matching no sale in this database has to be REPORTED. The
    natural implementation skips it, and skipping silences the one thing
    worth knowing — that disposal was never imported at all.

And one that exists because of this change specifically: correcting the
sales does NOT correct the position. The export is a disposal report, so
lots.avg_cost keeps its year-start mark and unrealised P&L keeps meaning
"since the start of the year". "EBAY is fixed" is the obvious wrong reading,
so the output has to say otherwise and a test has to hold it there.
"""

import subprocess
import sys
from datetime import date
from pathlib import Path

import pytest
from sqlmodel import Session, SQLModel, create_engine, select

from app.models import Account, Lot, TaxType, Trade, TradeAction

import correct_cost_basis_from_broker as mod
from broker_gl import BrokerGLUnusable, GainLossRow
from correct_cost_basis_from_broker import correct_from_broker

USER = "user-under-test"
ACCOUNT = "E*TRADE"


@pytest.fixture()
def session():
    engine = create_engine("sqlite://")
    SQLModel.metadata.create_all(engine)
    with Session(engine) as s:
        yield s


@pytest.fixture()
def ebay(session):
    acct = Account(user_id=USER, name=ACCOUNT, tax_type=TaxType.taxable)
    session.add(acct)
    session.commit()
    session.refresh(acct)
    lot = Lot(user_id=USER, account_id=acct.id, ticker="EBAY",
              opening_shares=3150, opening_cost_per_share=87.10,
              opening_date=date(2026, 1, 1), current_shares=2622, avg_cost=87.10, avg_cost_source="markdown")
    session.add(lot)
    session.commit()
    session.refresh(lot)
    return lot


def _sell(session, lot, shares, price, day, cost=87.10, source="replayed"):
    t = Trade(lot_id=lot.id, action=TradeAction.sell, shares=shares, price=price,
              trade_date=date.fromisoformat(day),
              cost_basis_per_share=cost, cost_basis_source=source)
    session.add(t)
    session.commit()
    session.refresh(t)
    return t


def _gl(ticker="EBAY", qty=213, day="2026-03-02", cost=63.84, plan="RS",
        acquired="2024-12-15"):
    # Through build() rather than the constructor. GainLossRow gained a
    # required acquired_date when three brokers had to share one shape, and
    # routing these fixtures through the factory means they also cross the
    # cost guard — a fixture that could not be built from a real export is
    # not a fixture worth testing against.
    return GainLossRow.build(
        ticker=ticker, plan_type=plan, quantity=qty,
        acquired_date=date.fromisoformat(acquired),
        sell_date=date.fromisoformat(day), cost_per_share=cost,
    )


class TestCorrection:
    def test_a_matching_sale_takes_the_brokers_basis(self, session, ebay):
        sale = _sell(session, ebay, 213, 89.42, "2026-03-02")
        correct_from_broker(session, user_id=USER, account_name=ACCOUNT,
                            broker="etrade",
                            rows=[_gl()], write=True, out=lambda _: None)
        session.expire_all()
        after = session.get(Trade, sale.id)
        assert after.cost_basis_per_share == pytest.approx(63.84)
        assert after.cost_basis_source == "broker_gl"

    def test_two_sales_on_one_date_both_take_the_weighted_figure(self, session, ebay):
        # The broker reports per tax lot; this database records per order,
        # and one date here holds two orders.
        a = _sell(session, ebay, 94, 98.10, "2026-04-06")
        b = _sell(session, ebay, 104, 96.19, "2026-04-06")
        rows = [_gl(qty=36, day="2026-04-06", cost=65.28),
                _gl(qty=41, day="2026-04-06", cost=65.28)]
        correct_from_broker(session, user_id=USER, account_name=ACCOUNT,
                            broker="etrade",
                            rows=rows, write=True, out=lambda _: None)
        session.expire_all()
        assert session.get(Trade, a.id).cost_basis_per_share == pytest.approx(65.28)
        assert session.get(Trade, b.id).cost_basis_per_share == pytest.approx(65.28)

    def test_a_sale_the_export_does_not_cover_is_left_alone(self, session, ebay):
        # The other branch. Without it, an implementation that rewrites every
        # sale passes the tests above.
        untouched = _sell(session, ebay, 207, 112.58, "2026-07-02")
        correct_from_broker(session, user_id=USER, account_name=ACCOUNT,
                            broker="etrade",
                            rows=[_gl()], write=True, out=lambda _: None)
        session.expire_all()
        after = session.get(Trade, untouched.id)
        assert after.cost_basis_per_share == pytest.approx(87.10)
        assert after.cost_basis_source == "replayed"

    def test_a_sale_that_had_no_basis_is_counted_as_newly_computable(self, session, ebay):
        # NULL -> a figure is not a delta of zero: that sale was excluded
        # from the realised total entirely and now joins it. Folding it into
        # the same number as "the basis moved" reports +0.00 while the
        # taxable total gains a whole sale, which is the shape of wrongness
        # this repo keeps meeting.
        _sell(session, ebay, 213, 89.42, "2026-03-02", cost=None, source=None)
        plan = correct_from_broker(session, user_id=USER, account_name=ACCOUNT,
                            broker="etrade",
                                   rows=[_gl()], write=True, out=lambda _: None)
        assert plan.realized_delta == pytest.approx(0.0), (
            "no sale had a prior basis, so nothing moved"
        )
        assert plan.newly_computable == 1
        assert plan.newly_computable_pnl == pytest.approx((89.42 - 63.84) * 213)

    def test_the_reported_delta_is_the_change_in_realised_pnl(self, session, ebay):
        _sell(session, ebay, 213, 89.42, "2026-03-02")
        plan = correct_from_broker(session, user_id=USER, account_name=ACCOUNT,
                            broker="etrade",
                                   rows=[_gl()], write=True, out=lambda _: None)
        # basis falls 87.10 -> 63.84 on 213 shares, so gain rises.
        assert plan.realized_delta == pytest.approx((87.10 - 63.84) * 213)


class TestDryRunAndOrder:
    def test_nothing_is_written_without_the_write_flag(self, session, ebay):
        sale = _sell(session, ebay, 213, 89.42, "2026-03-02")
        correct_from_broker(session, user_id=USER, account_name=ACCOUNT,
                            broker="etrade",
                            rows=[_gl()], out=lambda _: None)
        session.expire_all()
        assert session.get(Trade, sale.id).cost_basis_per_share == pytest.approx(87.10)

    def test_the_rollback_discards_real_pending_work(self, session, ebay):
        _sell(session, ebay, 213, 89.42, "2026-03-02")
        pending = {}
        original = session.rollback

        def spy():
            pending["dirty"] = len(session.dirty)
            return original()

        session.rollback = spy
        correct_from_broker(session, user_id=USER, account_name=ACCOUNT,
                            broker="etrade",
                            rows=[_gl()], out=lambda _: None)
        assert pending.get("dirty", 0) > 0

    def test_the_report_is_produced_before_the_commit(self, session, ebay):
        _sell(session, ebay, 213, 89.42, "2026-03-02")
        log = []
        original = session.commit

        def spy():
            log.append(("COMMIT", None))
            return original()

        session.commit = spy
        correct_from_broker(session, user_id=USER, account_name=ACCOUNT,
                            broker="etrade", rows=[_gl()],
                            write=True, out=lambda line: log.append(("out", line)))
        kinds = [k for k, _ in log]
        assert "COMMIT" in kinds
        assert kinds.index("COMMIT") == len(kinds) - 1


class TestReportingGaps:
    def test_a_broker_row_matching_no_sale_is_reported_not_skipped(self, session, ebay):
        _sell(session, ebay, 213, 89.42, "2026-03-02")
        rows = [_gl(), _gl(ticker="OKLO", day="2026-05-14", cost=61.0)]
        plan = correct_from_broker(session, user_id=USER, account_name=ACCOUNT,
                            broker="etrade",
                                   rows=rows, out=lambda _: None)
        assert any("OKLO" in line for line in plan.unmatched_broker_dates)

    def test_the_output_says_the_position_itself_is_not_corrected(self, session, ebay):
        # The export covers disposals. Reading "EBAY corrected" off this
        # report and assuming unrealised P&L is now on an acquisition basis
        # is the mistake worth spending a line to prevent.
        _sell(session, ebay, 213, 89.42, "2026-03-02")
        printed = []
        correct_from_broker(session, user_id=USER, account_name=ACCOUNT,
                            broker="etrade",
                            rows=[_gl()], write=True, out=printed.append)
        text = "\n".join(printed)
        assert "avg_cost" in text and "unrealised" in text.lower()
        session.expire_all()
        assert session.get(Lot, ebay.id).avg_cost == pytest.approx(87.10)


class TestIdempotence:
    def test_a_second_run_corrects_nothing(self, session, ebay):
        _sell(session, ebay, 213, 89.42, "2026-03-02")
        correct_from_broker(session, user_id=USER, account_name=ACCOUNT,
                            broker="etrade",
                            rows=[_gl()], write=True, out=lambda _: None)
        second = correct_from_broker(session, user_id=USER, account_name=ACCOUNT,
                            broker="etrade",
                                     rows=[_gl()], write=True, out=lambda _: None)
        assert second.to_correct == []
        assert second.realized_delta == pytest.approx(0.0)


class TestGates:
    def test_an_unknown_account_is_refused(self, session, ebay):
        with pytest.raises(BrokerGLUnusable, match="no account named"):
            correct_from_broker(session, user_id=USER, account_name="Nowhere",
                                broker="etrade",
                                rows=[_gl()], out=lambda _: None)


class TestTheDocumentedInvocation:
    def test_the_command_in_the_docstring_actually_runs(self):
        repo = Path(__file__).resolve().parents[2]
        result = subprocess.run(
            [sys.executable,
             str(repo / "scripts" / "correct_cost_basis_from_broker.py"), "--help"],
            cwd=repo / "backend", capture_output=True, text=True,
        )
        assert result.returncode == 0, result.stderr
        assert "--gain-loss" in result.stdout
