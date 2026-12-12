"""The backfill script: what it writes, what it refuses, and in what order.

Three of these tests exist because of specific failures this repository has
already had, and each is written to observe the thing that went wrong rather
than the thing that looks like it:

  * dry-run. "Nothing was written" is also true of a dry-run that returns
    before building anything, and a fake dry-run defers every uniqueness
    and constraint failure to the real run -- by which time there is no
    dry-run left. So the assertion is on the session having pending objects
    at the moment it rolls back.

  * ordering. The reconciliation output has to be produced BEFORE commit,
    not merely produced. `production-data-import` printed after commit; the
    first real run showed a wrong tax_type and the row was already in.
    Asserting that both happen passes either way, so the assertion is on
    their order in one interleaved log.

  * invocation. The docstring promises a way to run this. That promise is
    only worth something if a test actually runs it that way -- through
    subprocess, from a working directory that has not been fixed up by
    conftest. The last script's promised invocation did not work at all
    while 28 tests were green.
"""

import subprocess
import sys
import uuid
from datetime import date
from pathlib import Path

import pytest
from sqlmodel import Session, SQLModel, create_engine, select

from app.models import Account, Lot, LotStatus, Trade, TradeAction

import backfill_cost_basis as mod
from backfill_cost_basis import backfill
from closed_positions import ClosedPosition, ClosedPositionsUnusable

USER = "user-under-test"


@pytest.fixture()
def session():
    engine = create_engine("sqlite://")
    SQLModel.metadata.create_all(engine)
    with Session(engine) as s:
        yield s


def _account(session, name="Roth IRA", tax_type="taxable"):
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


def _trade(session, lot, action, shares, price, day, **kw):
    t = Trade(lot_id=lot.id, action=TradeAction(action), shares=shares, price=price,
              trade_date=date.fromisoformat(day), **kw)
    session.add(t)
    session.commit()
    session.refresh(t)
    return t


def _replayable(session):
    """A lot whose whole history is in the ledger: two buys then a sale."""
    acct = _account(session)
    lot = _lot(session, acct, "AAA", current_shares=15, avg_cost=15.0,
               status=LotStatus.active)
    _trade(session, lot, "buy", 10, 10.0, "2026-01-05")
    _trade(session, lot, "buy", 10, 20.0, "2026-02-05")
    sale = _trade(session, lot, "sell", 5, 99.0, "2026-03-05")
    return lot, sale


class TestDryRunIsTheDefault:
    def test_nothing_is_written_without_the_write_flag(self, session):
        _, sale = _replayable(session)
        backfill(session, user_id=USER, out=lambda _: None)
        session.expire_all()
        assert session.get(Trade, sale.id).cost_basis_per_share is None

    def test_the_rollback_discards_real_pending_work(self, session):
        # The assertion that matters. A dry-run implemented as "work out the
        # plan and return" satisfies the test above perfectly, and postpones
        # every constraint violation to the real run.
        _replayable(session)
        pending = {}
        original = session.rollback

        def spy():
            pending["dirty"] = len(session.dirty)
            return original()

        session.rollback = spy
        backfill(session, user_id=USER, out=lambda _: None)
        assert pending.get("dirty", 0) > 0, (
            "rolled back with nothing pending: the write path was never walked, "
            "so a constraint violation would not surface until the real run"
        )

    def test_the_write_flag_actually_writes(self, session):
        # Otherwise every test here passes against a script that can only
        # ever do nothing.
        _, sale = _replayable(session)
        backfill(session, user_id=USER, write=True, out=lambda _: None)
        session.expire_all()
        written = session.get(Trade, sale.id)
        assert written.cost_basis_per_share == pytest.approx(15.0)
        assert written.cost_basis_source == "replayed"


class TestReconciliationComesFirst:
    def test_the_report_is_produced_before_the_commit(self, session):
        _replayable(session)
        log = []
        original = session.commit

        def spy():
            log.append(("COMMIT", None))
            return original()

        session.commit = spy
        backfill(session, user_id=USER, write=True, out=lambda line: log.append(("out", line)))

        kinds = [k for k, _ in log]
        assert "COMMIT" in kinds, "nothing was committed, so the order proves nothing"
        assert kinds.index("COMMIT") == len(kinds) - 1, (
            "output came after the commit: at that point a wrong figure spotted in "
            "the report is already in the database"
        )


class TestTheReportSeparatesTheThreeKinds:
    def test_a_ledger_that_does_not_reconcile_is_a_defect_not_a_skip(self, session):
        # The ledger replays to a different share count than the lot holds,
        # so some trade is missing. Filing it under "left NULL" would read
        # as a decision; it is a data defect.
        acct = _account(session)
        lot = _lot(session, acct, "MCHI", current_shares=138.15, avg_cost=40.0)
        _trade(session, lot, "buy", 120.0, 38.0, "2026-01-09")
        _trade(session, lot, "sell", 2.0, 55.0, "2026-04-09")
        plan = backfill(session, user_id=USER, out=lambda _: None)
        assert any("MCHI" in d for d in plan.defects_incomplete)
        assert not any("MCHI" in s for s in plan.left_null)

    def test_a_markdown_row_matching_no_sale_is_reported_not_skipped(self, session):
        # D6. Skipping is the natural implementation and it silences the one
        # thing worth knowing: that position has no rows in the database at
        # all. OKLO is not in this database in any form.
        _replayable(session)
        rows = [ClosedPosition(ticker="OKLO", account="ETRADE", shares=25,
                               avg_cost=61.0, sell_date=date(2026, 5, 19), pnl=680.0)]
        plan = backfill(session, user_id=USER, closed_rows=rows, out=lambda _: None)
        assert any("OKLO" in d for d in plan.defects_markdown_only)

    def test_the_two_defect_kinds_are_not_merged(self, session):
        # They have completely different causes and different fixes, and a
        # single "problems" list makes both look like the same shrug.
        acct = _account(session)
        lot = _lot(session, acct, "MCHI", current_shares=138.15, avg_cost=40.0)
        _trade(session, lot, "buy", 120.0, 38.0, "2026-01-09")
        _trade(session, lot, "sell", 2.0, 55.0, "2026-04-09")
        rows = [ClosedPosition(ticker="OKLO", account="ETRADE", shares=25,
                               avg_cost=61.0, sell_date=date(2026, 5, 19), pnl=680.0)]
        plan = backfill(session, user_id=USER, closed_rows=rows, out=lambda _: None)
        assert not any("OKLO" in d for d in plan.defects_incomplete)
        assert not any("MCHI" in d for d in plan.defects_markdown_only)

    def test_all_three_sections_reach_the_output(self, session):
        # The plan object being right is not the same as the human seeing it.
        acct = _account(session, name="ETRADE")
        lot = _lot(session, acct, "MCHI", current_shares=138.15, avg_cost=40.0)
        _trade(session, lot, "buy", 120.0, 38.0, "2026-01-09")
        _trade(session, lot, "sell", 2.0, 55.0, "2026-04-09")
        _replayable(session)
        rows = [ClosedPosition(ticker="OKLO", account="ETRADE", shares=25,
                               avg_cost=61.0, sell_date=date(2026, 5, 19), pnl=680.0)]
        printed = []
        backfill(session, user_id=USER, closed_rows=rows, out=printed.append)
        text = "\n".join(printed)
        assert "AAA" in text and "MCHI" in text and "OKLO" in text


class TestImportedFromMarkdown:
    def test_a_sale_with_no_acquisition_record_takes_the_brokers_figure(self, session):
        # Matched on (ticker, sell date) alone: the markdown files this under
        # an account that does not exist, at the two accounts' combined share
        # count. Both differ from the database row on purpose.
        acct = _account(session)
        lot = _lot(session, acct, "EOSE", current_shares=0, avg_cost=None,
                   status=LotStatus.closed)
        sale = _trade(session, lot, "sell", 100.0, 12.40, "2026-03-11")
        rows = [ClosedPosition(ticker="EOSE", account="Both Roth", shares=170,
                               avg_cost=7.95, sell_date=date(2026, 3, 11), pnl=756.5)]
        backfill(session, user_id=USER, closed_rows=rows, write=True, out=lambda _: None)
        session.expire_all()
        written = session.get(Trade, sale.id)
        assert written.cost_basis_per_share == pytest.approx(7.95)
        assert written.cost_basis_source == "imported"

    def test_a_sale_with_no_acquisition_record_and_no_markdown_row_stays_null(self, session):
        # closed_rows=[] means the file WAS read and this sale is not in it.
        acct = _account(session)
        lot = _lot(session, acct, "DIS", current_shares=0, avg_cost=None,
                   status=LotStatus.closed)
        sale = _trade(session, lot, "sell", 10.0, 90.0, "2026-04-01")
        plan = backfill(session, user_id=USER, closed_rows=[], write=True,
                        out=lambda _: None)
        session.expire_all()
        assert session.get(Trade, sale.id).cost_basis_per_share is None
        assert any("DIS" in s for s in plan.left_null)

    def test_running_without_the_file_at_all_is_refused_not_reported_as_absent(self, session):
        # "No matching row in positions.md" and "positions.md was never
        # opened" produce the same line and the same count, and the first is
        # a decision while the second is a missing argument. Worse, the line
        # asserts something about a file that was not read.
        #
        # Only refuse when the file is actually needed: a run with no such
        # sale has nothing to look up and should not demand the path.
        acct = _account(session)
        lot = _lot(session, acct, "DIS", current_shares=0, avg_cost=None,
                   status=LotStatus.closed)
        _trade(session, lot, "sell", 10.0, 90.0, "2026-04-01")
        with pytest.raises(mod.ExternalSourceRequired, match="DIS"):
            backfill(session, user_id=USER, write=True, out=lambda _: None)

    def test_a_run_that_needs_no_external_source_does_not_demand_the_file(self, session):
        # The other branch of the same condition. Requiring --positions
        # unconditionally would make every ordinary run depend on a file
        # this repository does not own.
        _replayable(session)
        plan = backfill(session, user_id=USER, write=True, out=lambda _: None)
        assert plan.to_write


class TestTheShortfallGate:
    def test_filling_fewer_than_planned_refuses_the_whole_run(self, session):
        # "Filled 16" and "filled 10" are the same shape of output and nobody
        # counts the lines. The gate used to live in closed_positions, in a
        # matcher nothing called; it is here now, where the matching happens
        # and where the rows that did not line up can be named.
        acct = _account(session)
        lot = _lot(session, acct, "EOSE", current_shares=0, avg_cost=None,
                   status=LotStatus.closed)
        _trade(session, lot, "sell", 100.0, 12.40, "2026-03-11")
        rows = [ClosedPosition(ticker="EOSE", account="Both Roth", shares=170,
                               avg_cost=7.95, sell_date=date(2026, 3, 11), pnl=756.5)]
        with pytest.raises(ClosedPositionsUnusable, match="matched 1"):
            backfill(session, user_id=USER, closed_rows=rows, expected_imports=2,
                     write=True, out=lambda _: None)
        session.expire_all()
        assert session.exec(select(Trade)).first().cost_basis_per_share is None

    def test_the_refusal_names_what_did_not_line_up(self, session):
        # A count alone says something is wrong and leaves the operator to
        # find out what -- and the natural thing to do with an unmatched
        # markdown row is skip it, which is how "this position was never
        # imported" gets silenced.
        _replayable(session)
        rows = [ClosedPosition(ticker="OKLO", account="ETRADE", shares=25,
                               avg_cost=61.0, sell_date=date(2026, 5, 19), pnl=680.0)]
        with pytest.raises(ClosedPositionsUnusable, match="OKLO"):
            backfill(session, user_id=USER, closed_rows=rows, expected_imports=1,
                     write=True, out=lambda _: None)

    def test_a_matching_count_passes(self, session):
        # Otherwise a gate that always refuses satisfies both tests above.
        acct = _account(session)
        lot = _lot(session, acct, "EOSE", current_shares=0, avg_cost=None,
                   status=LotStatus.closed)
        _trade(session, lot, "sell", 100.0, 12.40, "2026-03-11")
        rows = [ClosedPosition(ticker="EOSE", account="Both Roth", shares=170,
                               avg_cost=7.95, sell_date=date(2026, 3, 11), pnl=756.5)]
        plan = backfill(session, user_id=USER, closed_rows=rows, expected_imports=1,
                        write=True, out=lambda _: None)
        assert len(plan.to_write) == 1

    def test_a_markdown_row_on_a_different_date_does_not_match(self, session):
        # Without the date in the key any later sale of the same ticker
        # would pick up an unrelated row's cost basis.
        acct = _account(session)
        lot = _lot(session, acct, "EOSE", current_shares=0, avg_cost=None,
                   status=LotStatus.closed)
        sale = _trade(session, lot, "sell", 100.0, 12.40, "2026-06-08")
        rows = [ClosedPosition(ticker="EOSE", account="Both Roth", shares=170,
                               avg_cost=7.95, sell_date=date(2026, 3, 11), pnl=756.5)]
        backfill(session, user_id=USER, closed_rows=rows, write=True, out=lambda _: None)
        session.expire_all()
        assert session.get(Trade, sale.id).cost_basis_per_share is None


class TestIdempotenceAndNonOverwrite:
    def test_a_second_run_does_not_report_already_imported_rows_as_missing(self, session):
        # The second run is when this section is actually read: the operator
        # re-runs the dry run to check what the first run did. An earlier
        # version counted "rows I filled from markdown THIS run", so on the
        # second run -- lot already filled, therefore skipped whole -- every
        # imported row reappeared under "recorded in positions.md, absent
        # from this database". The alarming section, alarming about nothing,
        # in the one situation where someone is reading it closely.
        acct = _account(session)
        lot = _lot(session, acct, "EOSE", current_shares=0, avg_cost=None,
                   status=LotStatus.closed)
        _trade(session, lot, "sell", 100.0, 12.40, "2026-03-11")
        rows = [ClosedPosition(ticker="EOSE", account="Both Roth", shares=170,
                               avg_cost=7.95, sell_date=date(2026, 3, 11), pnl=756.5)]

        first = backfill(session, user_id=USER, closed_rows=rows, write=True,
                         out=lambda _: None)
        assert first.defects_markdown_only == []

        second = backfill(session, user_id=USER, closed_rows=rows, write=True,
                          out=lambda _: None)
        assert second.to_write == []
        assert second.defects_markdown_only == [], (
            "a row imported by the previous run is being reported as never "
            "imported; that section is the one the operator is meant to believe"
        )

    def test_a_second_run_writes_nothing(self, session):
        _replayable(session)
        backfill(session, user_id=USER, write=True, out=lambda _: None)
        second = backfill(session, user_id=USER, write=True, out=lambda _: None)
        assert second.to_write == []

    def test_a_recorded_row_is_left_byte_for_byte_alone(self, session):
        # Read back from the database, not from the object in memory: an
        # implementation that assigns the same value it already had would
        # pass an in-memory comparison while bumping the row.
        #
        # The lot deliberately holds BOTH a recorded sale and one still
        # NULL. With only the recorded sale, the lot has nothing pending and
        # is skipped whole -- so the guard that protects individual recorded
        # rows is never reached and the test passes without exercising it.
        # A probe found exactly that: deleting the guard reddened nothing
        # here.
        acct = _account(session)
        lot = _lot(session, acct, "BBB", current_shares=4, avg_cost=10.0)
        _trade(session, lot, "buy", 10, 10.0, "2026-01-05")
        kept = _trade(session, lot, "sell", 5, 99.0, "2026-02-05",
                      cost_basis_per_share=12.34, cost_basis_source="recorded")
        also = _trade(session, lot, "sell", 1, 99.0, "2026-02-06")
        backfill(session, user_id=USER, write=True, out=lambda _: None)
        session.expire_all()
        after = session.get(Trade, kept.id)
        assert after.cost_basis_per_share == pytest.approx(12.34)
        assert after.cost_basis_source == "recorded"
        # And the sibling was filled, proving the lot was processed rather
        # than skipped -- without this the assertions above hold vacuously.
        assert session.get(Trade, also.id).cost_basis_source == "replayed"


class TestNothingFallsThroughTheReport:
    def test_every_pending_sale_lands_in_exactly_one_section(self, session):
        # The sections are the whole output. A sale that reaches none of them
        # has been dropped, and the report looks entirely normal without it:
        # the counts are self-consistent because they are counts OF the
        # sections. Only comparing against the database catches it.
        #
        # This invariant was checked by hand against a real database (3
        # pending sales, one in each of three sections) and then written
        # down, because a hand check does not survive the next change.
        one = _account(session, name="One")
        two = _account(session, name="Two")

        fillable = _lot(session, one, "AAA", current_shares=15, avg_cost=15.0)
        _trade(session, fillable, "buy", 10, 10.0, "2026-01-05")
        _trade(session, fillable, "buy", 10, 20.0, "2026-02-05")
        _trade(session, fillable, "sell", 5, 99.0, "2026-03-05")

        broken = _lot(session, two, "MCHI", current_shares=999.0, avg_cost=40.0)
        _trade(session, broken, "buy", 120.0, 38.0, "2026-01-09")
        _trade(session, broken, "sell", 2.0, 55.0, "2026-04-09")

        orphan = _lot(session, one, "DIS", current_shares=0, avg_cost=None,
                      status=LotStatus.closed)
        _trade(session, orphan, "sell", 10.0, 90.0, "2026-04-01")

        plan = backfill(session, user_id=USER, closed_rows=[], out=lambda _: None)

        pending = session.exec(
            select(Trade).where(Trade.action == TradeAction.sell,
                                Trade.cost_basis_per_share == None)  # noqa: E711
        ).all()
        assert len(pending) == 3

        tickers = {"AAA": fillable, "MCHI": broken, "DIS": orphan}
        for name in tickers:
            hits = sum(
                1
                for bucket in (plan.to_write, plan.left_null,
                               plan.defects_incomplete, plan.defects_markdown_only)
                for line in bucket
                if line.startswith(name + " ")
            )
            assert hits == 1, f"{name} appears in {hits} sections, expected exactly 1"


class TestUndo:
    def test_the_documented_undo_sql_reverses_the_backfill_and_spares_recorded(self, session):
        acct = _account(session)
        # 10 + 10 - 5 - 1 = 14. The reconciliation check is real, and a
        # fixture that does not add up is reported as a defect rather than
        # filled -- which is what it should do.
        lot = _lot(session, acct, "AAA", current_shares=14, avg_cost=15.0)
        _trade(session, lot, "buy", 10, 10.0, "2026-01-05")
        _trade(session, lot, "buy", 10, 20.0, "2026-02-05")
        filled = _trade(session, lot, "sell", 5, 99.0, "2026-03-05")
        kept = _trade(session, lot, "sell", 1, 99.0, "2026-03-06",
                      cost_basis_per_share=12.34, cost_basis_source="recorded")

        backfill(session, user_id=USER, write=True, out=lambda _: None)
        session.expire_all()
        assert session.get(Trade, filled.id).cost_basis_per_share is not None

        session.exec(mod.UNDO_SQL)
        session.commit()
        session.expire_all()

        assert session.get(Trade, filled.id).cost_basis_per_share is None
        assert session.get(Trade, filled.id).cost_basis_source is None
        assert session.get(Trade, kept.id).cost_basis_per_share == pytest.approx(12.34)
        assert session.get(Trade, kept.id).cost_basis_source == "recorded"


class TestTheCommandLineSurface:
    def test_main_returns_1_instead_of_raising_when_the_file_is_missing(
        self, session, monkeypatch, capsys
    ):
        # main() is the only thing production ever runs, and the whole point
        # of catching this exception is the message the operator sees. An
        # untested catch is indistinguishable from a traceback until the day
        # it fires.
        acct = _account(session)
        lot = _lot(session, acct, "DIS", current_shares=0, avg_cost=None,
                   status=LotStatus.closed)
        _trade(session, lot, "sell", 10.0, 90.0, "2026-04-01")

        class _Ctx:
            def __enter__(self_inner):
                return session

            def __exit__(self_inner, *exc):
                return False

        monkeypatch.setattr(mod, "create_engine", lambda url: None)
        monkeypatch.setattr(mod, "Session", lambda engine: _Ctx())
        monkeypatch.setattr(mod, "_settings_database_url", lambda: "sqlite://",
                            raising=False)

        code = mod.main(["--user-id", USER])
        assert code == 1
        assert "refusing to run" in capsys.readouterr().out

    def test_main_returns_0_on_an_ordinary_dry_run(self, session, monkeypatch, capsys):
        # The other branch. Without it, an implementation that returns 1
        # unconditionally passes the test above.
        _replayable(session)

        class _Ctx:
            def __enter__(self_inner):
                return session

            def __exit__(self_inner, *exc):
                return False

        monkeypatch.setattr(mod, "create_engine", lambda url: None)
        monkeypatch.setattr(mod, "Session", lambda engine: _Ctx())
        monkeypatch.setattr(mod, "_settings_database_url", lambda: "sqlite://",
                            raising=False)

        assert mod.main(["--user-id", USER]) == 0
        assert "dry run" in capsys.readouterr().out


class TestDuplicateMarkdownRows:
    def test_two_markdown_rows_for_the_same_sale_are_refused_here_too(self, session):
        # closed_positions rejects this, but only through
        # match_closed_positions -- and a second, inline matcher in the
        # backfill would not go through it. Two matchers is one matcher plus
        # a future divergence, and the divergence is silent: whichever row
        # happens to be first supplies the cost basis.
        acct = _account(session)
        lot = _lot(session, acct, "EOSE", current_shares=0, avg_cost=None,
                   status=LotStatus.closed)
        _trade(session, lot, "sell", 100.0, 12.40, "2026-03-11")
        rows = [
            ClosedPosition(ticker="EOSE", account="Both Roth", shares=170,
                           avg_cost=7.95, sell_date=date(2026, 3, 11), pnl=756.5),
            ClosedPosition(ticker="EOSE", account="ETRADE", shares=70,
                           avg_cost=9.10, sell_date=date(2026, 3, 11), pnl=231.0),
        ]
        with pytest.raises(ClosedPositionsUnusable, match="more than once"):
            backfill(session, user_id=USER, closed_rows=rows, write=True,
                     out=lambda _: None)


class TestTheDocumentedInvocation:
    def test_the_command_in_the_docstring_actually_runs(self):
        # Not "the module imports". This runs it the way the docstring says
        # to, through subprocess, from backend/ -- the only shape that would
        # have caught the last script, whose promised invocation failed on
        # sys.path while every test passed through conftest.
        repo = Path(__file__).resolve().parents[2]
        result = subprocess.run(
            [sys.executable, str(repo / "scripts" / "backfill_cost_basis.py"), "--help"],
            cwd=repo / "backend",
            capture_output=True,
            text=True,
        )
        assert result.returncode == 0, result.stderr
        assert "--write" in result.stdout
