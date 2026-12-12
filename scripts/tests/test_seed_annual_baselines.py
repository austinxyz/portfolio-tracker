"""Seeding the year-start baseline.

Same shape as backfill_cost_basis, and for the same reasons — the two that
cost this repo real time are worth restating where the tests are:

  * "nothing was written" is also true of a dry-run that returns before
    building anything, and that kind defers every constraint violation to
    the real run, when there is no dry-run left. So the assertion is on the
    session holding pending objects at the moment it rolls back.

  * the reconciliation has to be printed BEFORE commit, not merely printed.
    production-data-import printed after; the first real run showed a wrong
    value and the row was already in. Asserting both happened passes either
    way, so the assertion is on their order in one interleaved log.

The gate that is specific to this script: a lot whose ledger says it held
shares at the start of the year, with no recorded opening_shares, must stop
the run. Treating it as zero does not fail — it produces a number, and that
number counts the position's entire year of appreciation as gain.
"""

import subprocess
import sys
from datetime import date
from pathlib import Path

import pytest
from sqlmodel import Session, SQLModel, create_engine, select

from app.models import Account, AnnualBaseline, Lot, LotStatus, TaxType, Trade, TradeAction

import seed_annual_baselines as mod
from seed_annual_baselines import BaselineUnusable, seed_baselines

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


def _trade(session, lot, action, shares, price, day):
    t = Trade(lot_id=lot.id, action=TradeAction(action), shares=shares,
              price=price, trade_date=date.fromisoformat(day))
    session.add(t)
    session.commit()
    return t


def _carried_in(session, shares=3150, opening_cost=87.10, ticker="EBAY"):
    """A lot held before the ledger starts: the shape that needs a baseline."""
    acct = _account(session)
    lot = _lot(session, acct, ticker, opening_shares=shares,
               opening_cost_per_share=opening_cost, opening_date=JAN1,
               current_shares=shares, avg_cost=opening_cost)
    return lot


def _opened_this_year(session, ticker="OKLO"):
    """Bought entirely within the year: needs no baseline, and that is not a gap."""
    acct = _account(session, name="RH")
    lot = _lot(session, acct, ticker, current_shares=25, avg_cost=61.0)
    _trade(session, lot, "buy", 25, 61.0, "2026-02-10")
    return lot


class TestDryRunIsTheDefault:
    def test_nothing_is_written_without_the_write_flag(self, session):
        _carried_in(session)
        seed_baselines(session, user_id=USER, as_of=JAN1, out=lambda _: None)
        session.expire_all()
        assert session.exec(select(AnnualBaseline)).all() == []

    def test_the_rollback_discards_real_pending_work(self, session):
        # The assertion that matters. A dry-run that works out the plan and
        # returns satisfies the test above perfectly while postponing every
        # constraint violation to the real run.
        _carried_in(session)
        pending = {}
        original = session.rollback

        def spy():
            pending["new"] = len(session.new)
            return original()

        session.rollback = spy
        seed_baselines(session, user_id=USER, as_of=JAN1, out=lambda _: None)
        assert pending.get("new", 0) > 0, (
            "rolled back with nothing staged: the write path was never walked, "
            "so a constraint violation would not surface until the real run"
        )

    def test_the_write_flag_actually_writes(self, session):
        # Without this every test here passes against a script that can only
        # ever do nothing.
        lot = _carried_in(session)
        seed_baselines(session, user_id=USER, as_of=JAN1, write=True, out=lambda _: None)
        session.expire_all()
        row = session.exec(select(AnnualBaseline)).one()
        assert row.lot_id == lot.id
        assert row.shares == pytest.approx(3150)
        assert row.price_per_share == pytest.approx(87.10)
        assert row.source == "jan1_statement"


class TestReconciliationComesFirst:
    def test_the_report_is_produced_before_the_commit(self, session):
        _carried_in(session)
        log = []
        original = session.commit

        def spy():
            log.append(("COMMIT", None))
            return original()

        session.commit = spy
        seed_baselines(session, user_id=USER, as_of=JAN1, write=True,
                       out=lambda line: log.append(("out", line)))

        kinds = [k for k, _ in log]
        assert "COMMIT" in kinds, "nothing was committed, so the order proves nothing"
        assert kinds.index("COMMIT") == len(kinds) - 1, (
            "output came after the commit: a wrong figure spotted in the report "
            "is already in the database by then"
        )


class TestTheMissingBaselineGate:
    def test_a_lot_that_held_shares_with_no_opening_record_stops_the_run(self, session):
        # Its ledger sells shares it never bought, so it must have held them
        # before the ledger starts -- but nothing recorded how many.
        acct = _account(session, name="Chase")
        lot = _lot(session, acct, "MCHI", current_shares=0, avg_cost=None,
                   status=LotStatus.closed)
        _trade(session, lot, "sell", 40, 55.0, "2026-05-22")
        with pytest.raises(BaselineUnusable, match="MCHI"):
            seed_baselines(session, user_id=USER, as_of=JAN1, out=lambda _: None)

    def test_the_gate_names_the_account_too(self, session):
        # A ticker alone is not enough to find the row: the same ticker is
        # held in more than one account in this data.
        acct = _account(session, name="Chase")
        lot = _lot(session, acct, "MCHI", current_shares=0, avg_cost=None,
                   status=LotStatus.closed)
        _trade(session, lot, "sell", 40, 55.0, "2026-05-22")
        with pytest.raises(BaselineUnusable, match="Chase"):
            seed_baselines(session, user_id=USER, as_of=JAN1, out=lambda _: None)

    def test_a_lot_opened_within_the_year_is_not_a_gap(self, session):
        # The other branch of the same condition. Without it, an
        # implementation that refuses every lot without opening_shares
        # passes the two tests above.
        _opened_this_year(session)
        plan = seed_baselines(session, user_id=USER, as_of=JAN1, write=True,
                              out=lambda _: None)
        session.expire_all()
        assert session.exec(select(AnnualBaseline)).all() == []
        assert plan.to_write == []


class TestTheDerivedCountIsReportedNotEnforced:
    def test_a_mismatch_is_written_anyway_and_both_numbers_are_shown(self, session):
        # Derived = current shares - buys + sells. Three lots in the real
        # data disagree with the recorded figure for known reasons (test
        # data, a monthly-statement share reconciliation, DRIP rounding).
        # Blocking on that turns a data-quality note into "the script will
        # not run".
        acct = _account(session)
        lot = _lot(session, acct, "VOO", opening_shares=100.0,
                   opening_cost_per_share=500.0, opening_date=JAN1,
                   current_shares=105.5, avg_cost=500.0)
        _trade(session, lot, "buy", 5.0, 510.0, "2026-03-01")  # derives to 100.5

        printed = []
        seed_baselines(session, user_id=USER, as_of=JAN1, write=True, out=printed.append)
        session.expire_all()

        row = session.exec(select(AnnualBaseline)).one()
        assert row.shares == pytest.approx(100.0), "recorded value is authoritative"

        text = "\n".join(printed)
        assert "100.0" in text and "100.5" in text, (
            "both the recorded and the derived figure must appear; a single "
            "number gives the reader nothing to compare"
        )


class TestIdempotence:
    def test_a_second_run_writes_nothing(self, session):
        _carried_in(session)
        seed_baselines(session, user_id=USER, as_of=JAN1, write=True, out=lambda _: None)
        second = seed_baselines(session, user_id=USER, as_of=JAN1, write=True,
                                out=lambda _: None)
        assert second.to_write == []
        session.expire_all()
        assert len(session.exec(select(AnnualBaseline)).all()) == 1


class TestTheDocumentedInvocation:
    def test_the_command_in_the_docstring_actually_runs(self):
        # Through subprocess, from backend/, the way the docstring says.
        # The previous script in this repo shipped with a documented command
        # that did not work at all while 28 tests were green, because every
        # one of them went through a conftest that had already fixed sys.path.
        repo = Path(__file__).resolve().parents[2]
        result = subprocess.run(
            [sys.executable, str(repo / "scripts" / "seed_annual_baselines.py"), "--help"],
            cwd=repo / "backend",
            capture_output=True,
            text=True,
        )
        assert result.returncode == 0, result.stderr
        assert "--write" in result.stdout
