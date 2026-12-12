"""Turning positions.md's two live tables into one bucket per ticker.

The headers below are copied VERBATIM from the real
`rwh-overlay/data/positions.md` -- both tables, in order. Copied, not
written from the requirement: a parser in this repository was once built
against an invented header and eight tests, two evaluator rounds and five
probes were all green on the shared invention.

TWO TABLES, TWO DIFFERENT SIGNALS. The Active table carries a `类型`
column; the ETF table does not (it has `赛道`, a sub-theme, which is NOT a
bucket name -- 电网储能 and 光互连 are both `thematic`). Membership of the
ETF table IS the bucket for those rows, and it is recoverable per row
because each parsed row carries its own keys.

THE ADBE SHAPE. One real row has `类型 = 🏦 蓝筹` -- a MAPPED type -- with
`Shares = 0` and `Status = Watch`. Excluding by "the type is one of the
watch types" would file it under blue_chip. The exclusion rule is
`shares = 0`, and the test below is the only one that can tell the two
rules apart.
"""

import pytest
from sqlmodel import Session, SQLModel, create_engine, select

from app.models import TickerBucket

from backfill_ticker_buckets import BucketsUnusable, backfill_buckets

# Verbatim from the real file, both tables.
ACTIVE_HEADER = (
    "| Ticker | 账户 | 类型 | Shares | Avg Cost | Entry Date | LTCG日 | Stop "
    "| Target 1 | Target 2 | Status | Notes |"
)
ETF_HEADER = "| 赛道 | Ticker | 账户 | Shares | Avg Cost | Entry Date | 目标% | Status | 备注 |"


def active_row(ticker, kind, shares=100, status="Active", account="Roth A"):
    return (f"| {ticker} | {account} | {kind} | {shares} | $10.00 | 2026-01-01 "
            f"| — |  |  |  | {status} | note |")


def etf_row(ticker, theme="电网储能", shares=10, account="Roth A"):
    return (f"| {theme} | {ticker} | {account} | {shares} | $10.00 | 2026-01-01 "
            f"| 6.6% | Active | note |")


def positions_md(active=(), etf=(), tmp_path=None, name="positions.md"):
    """Both tables, separated the way the real file separates them."""
    sep_active = "| " + " | ".join(["---"] * 12) + " |"
    sep_etf = "| " + " | ".join(["---"] * 9) + " |"
    parts = ["# Active Positions", "", ACTIVE_HEADER, sep_active, *active, ""]
    if etf:
        parts += ["# ETF 赛道仓位", "", ETF_HEADER, sep_etf, *etf, ""]
    path = tmp_path / name
    path.write_text("\n".join(parts), encoding="utf-8")
    return path


@pytest.fixture()
def session():
    engine = create_engine("sqlite://")
    SQLModel.metadata.create_all(engine)
    with Session(engine) as s:
        yield s


def buckets_in(session):
    return {b.ticker: b.bucket for b in session.exec(select(TickerBucket)).all()}


class TestTheMapping:
    def test_each_active_type_lands_in_its_bucket(self, session, tmp_path):
        path = positions_md(
            active=[
                active_row("SPY", "宽基"),
                active_row("NVDA", "🏦 蓝筹"),
                active_row("WOLF", "论文"),
                active_row("POET", "CC"),
                active_row("USL", "小仓"),
                active_row("EBAY", "锁定"),
                active_row("KWEB", "信仰仓"),
                active_row("TQQQ", "3×ETF"),
            ],
            tmp_path=tmp_path,
        )

        backfill_buckets(session, positions_path=path, write=True)

        assert buckets_in(session) == {
            "SPY": "broad",
            "NVDA": "blue_chip",
            "WOLF": "speculative",
            "POET": "speculative",
            "USL": "speculative",
            "EBAY": "locked",
            "KWEB": "china",
            "TQQQ": "leveraged",
        }


class TestTheEtfTableIsTheSeventhBucket:
    def test_membership_decides_it_and_the_sub_theme_does_not(
        self, session, tmp_path
    ):
        # 电网储能 and 光互连 are sub-themes, not bucket names. Two different
        # values in one fixture: an implementation that read 赛道 as the
        # bucket would produce two buckets here, and the CHECK would reject
        # both of them -- which is a different failure than the one this
        # test is about, so the assertion is on the values, not on an error.
        path = positions_md(
            active=[active_row("SPY", "宽基")],
            etf=[etf_row("GRID", theme="电网储能"), etf_row("COHR", theme="光互连")],
            tmp_path=tmp_path,
        )

        backfill_buckets(session, positions_path=path, write=True)

        assert buckets_in(session) == {
            "SPY": "broad", "GRID": "thematic", "COHR": "thematic",
        }


class TestUnknownTypesAbortEverything:
    def test_nothing_is_written_and_the_type_is_named(self, session, tmp_path):
        # No `other` bucket by design: a silent catch-all costs more than a
        # crash because nobody notices it. And the abort has to be total --
        # writing the rows it did understand would leave a half-classified
        # table that looks complete.
        path = positions_md(
            active=[active_row("SPY", "宽基"), active_row("XYZ", "新类型")],
            tmp_path=tmp_path,
        )

        with pytest.raises(BucketsUnusable) as err:
            backfill_buckets(session, positions_path=path, write=True)

        assert "新类型" in str(err.value)
        assert buckets_in(session) == {}


class TestExclusionIsByShareCountNotByType:
    def test_a_mapped_type_holding_nothing_is_excluded(self, session, tmp_path):
        # THE ADBE SHAPE, and the only test that separates the two rules.
        # `🏦 蓝筹` is a mapped type; the row holds zero shares and is a
        # Watch row. Excluding by "the type is one of 赛道/自选/Chen/rwh"
        # reads as more semantic and files this under blue_chip.
        path = positions_md(
            active=[
                active_row("NVDA", "🏦 蓝筹", shares=100),
                active_row("ADBE", "🏦 蓝筹", shares=0, status="Watch"),
            ],
            tmp_path=tmp_path,
        )

        plan = backfill_buckets(session, positions_path=path, write=True)

        assert buckets_in(session) == {"NVDA": "blue_chip"}
        assert plan.skipped_zero_shares == 1

    def test_a_watch_row_whose_type_is_unmapped_is_also_excluded(
        self, session, tmp_path
    ):
        # The other half: `rwh` is not in the mapping, and a zero-share row
        # must not abort the run over a type nobody was going to use.
        # Order matters -- the share check has to come first.
        path = positions_md(
            active=[active_row("NVDA", "🏦 蓝筹"), active_row("SHOP", "rwh", shares=0)],
            tmp_path=tmp_path,
        )

        backfill_buckets(session, positions_path=path, write=True)

        assert buckets_in(session) == {"NVDA": "blue_chip"}


class TestTheFileShapeIsGuarded:
    def test_a_row_with_neither_column_is_refused(self, session, tmp_path):
        # Neither signal means the parser is looking at a table this script
        # was not written for. Guessing is how a row gets misfiled.
        header = "| Ticker | 账户 | Shares | Status |"
        sep = "| --- | --- | --- | --- |"
        path = tmp_path / "positions.md"
        path.write_text(
            "\n".join(["# Active Positions", "", header, sep,
                       "| SPY | Roth A | 100 | Active |", ""]),
            encoding="utf-8",
        )

        with pytest.raises(BucketsUnusable) as err:
            backfill_buckets(session, positions_path=path, write=True)

        assert "类型" in str(err.value) and "赛道" in str(err.value)
        assert buckets_in(session) == {}


class TestDryRunIsTheDefault:
    def test_nothing_is_written_without_write(self, session, tmp_path):
        path = positions_md(active=[active_row("SPY", "宽基")], tmp_path=tmp_path)

        backfill_buckets(session, positions_path=path)

        assert buckets_in(session) == {}

    def test_the_dry_run_had_something_pending_before_it_rolled_back(
        self, session, tmp_path
    ):
        # Counting rows afterwards is not enough: an implementation that
        # returns early, having added nothing, passes that check while
        # never exercising the write path at all.
        path = positions_md(active=[active_row("SPY", "宽基")], tmp_path=tmp_path)
        seen = {}

        backfill_buckets(
            session, positions_path=path,
            before_rollback=lambda: seen.update(
                pending=[o.ticker for o in session.new if isinstance(o, TickerBucket)]
            ),
        )

        assert seen["pending"] == ["SPY"]


class TestReassigningATickerThatAlreadyHasABucket:
    """The update branch, which every fixture above skips by starting empty.

    Re-running the backfill after someone edits positions.md is the ordinary
    case -- that is what makes it a backfill rather than a one-off import.
    """

    def test_a_write_run_moves_it(self, session, tmp_path):
        session.add(TickerBucket(ticker="SPY", bucket="china"))
        session.commit()
        path = positions_md(active=[active_row("SPY", "宽基")], tmp_path=tmp_path)

        backfill_buckets(session, positions_path=path, write=True)

        assert buckets_in(session) == {"SPY": "broad"}

    def test_a_dry_run_discards_the_move(self, session, tmp_path):
        # The half the insert-only dry-run test cannot see. `session.new`
        # stays empty for an existing row, so a dry run that failed to roll
        # back a MUTATION would pass every other test in this file.
        session.add(TickerBucket(ticker="SPY", bucket="china"))
        session.commit()
        path = positions_md(active=[active_row("SPY", "宽基")], tmp_path=tmp_path)
        seen = {}

        backfill_buckets(
            session, positions_path=path,
            before_rollback=lambda: seen.update(
                dirty=[(o.ticker, o.bucket) for o in session.dirty
                       if isinstance(o, TickerBucket)]
            ),
        )

        assert seen["dirty"] == [("SPY", "broad")]   # the path was walked
        assert buckets_in(session) == {"SPY": "china"}   # and then discarded


class TestATickerInBothLiveTables:
    def test_it_is_refused_rather_than_last_write_wins(self, session, tmp_path):
        # Not observed in the real file, but the resolution would be
        # order-dependent and silent -- the one behaviour this script's
        # every other branch refuses to have.
        path = positions_md(
            active=[active_row("GRID", "宽基")],
            etf=[etf_row("GRID")],
            tmp_path=tmp_path,
        )

        with pytest.raises(BucketsUnusable) as err:
            backfill_buckets(session, positions_path=path, write=True)

        assert "GRID" in str(err.value)
        assert buckets_in(session) == {}


class TestTheReportSaysWhatTheDatabaseHolds:
    """The report used to derive from positions.md alone.

    Its output was byte-identical on an empty database and on a fully
    backfilled one, which made "re-run it and watch it flip" -- the only
    script-side evidence in the production runbook -- a check that could
    not fail.
    """

    def _lines(self, session, tmp_path, write=False):
        path = positions_md(
            active=[active_row("SPY", "宽基"), active_row("KWEB", "信仰仓")],
            tmp_path=tmp_path,
        )
        out = []
        backfill_buckets(
            session, positions_path=path, write=write, out=out.append
        )
        return "\n".join(out)

    def test_an_empty_database_reports_every_ticker_as_pending(
        self, session, tmp_path
    ):
        text = self._lines(session, tmp_path)

        assert "2 待写入" in text
        assert "0 已是当前值" in text

    def test_a_rerun_reports_every_ticker_as_already_current(
        self, session, tmp_path
    ):
        self._lines(session, tmp_path, write=True)

        text = self._lines(session, tmp_path)

        assert "0 待写入" in text
        assert "2 已是当前值" in text

    def test_a_ticker_whose_bucket_changed_is_pending_not_current(
        self, session, tmp_path
    ):
        # The one case that separates "the bucket matches" from "the ticker
        # exists". Judged by existence, a re-run after someone re-typed a
        # ticker reports "already current" -- lying in the single scenario
        # the line exists to report on.
        # SPY is already right; KWEB is present but in the wrong bucket.
        # An existence check calls both current and reports 0 pending.
        session.add(TickerBucket(ticker="SPY", bucket="broad"))
        session.add(TickerBucket(ticker="KWEB", bucket="broad"))
        session.commit()

        text = self._lines(session, tmp_path)

        assert "1 待写入" in text
        assert "1 已是当前值" in text

    def test_the_counts_are_printed_before_anything_is_staged(
        self, session, tmp_path
    ):
        # Order, not presence: printed after the write this is a receipt.
        #
        # The observation point has to be the print itself. A first attempt
        # compared the print's position against the rollback hook, and the
        # hook fires after both -- so moving the report past the staging
        # loop left it green. Asking what was staged *at the moment of
        # printing* is the only phrasing that can fail.
        path = positions_md(
            active=[active_row("SPY", "宽基")], tmp_path=tmp_path
        )
        staged_while_printing = []
        staged_at_the_end = []

        backfill_buckets(
            session,
            positions_path=path,
            out=lambda _line: staged_while_printing.append(len(session.new)),
            before_rollback=lambda: staged_at_the_end.append(len(session.new)),
        )

        assert staged_at_the_end == [1], "nothing was staged, so there is no order to check"
        assert staged_while_printing, "nothing was printed"
        assert set(staged_while_printing) == {0}
