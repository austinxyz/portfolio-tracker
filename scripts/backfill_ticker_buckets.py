"""Fill `ticker_buckets` from positions.md's two live tables.

WRITES TO THE DATABASE, and only with --write. Dry run by default, and the
dry run walks the whole write path before rolling back rather than
returning early -- a dry run that adds nothing satisfies "the table did not
change" while hiding every conflict that only surfaces on the real run.

TWO SOURCES, ONE OF THEM STRUCTURAL. Six buckets come from the Active
table's `类型` column. The seventh, `thematic`, comes from a row being IN
THE ETF TABLE at all: that table has no `类型` column, only `赛道`, which
is a sub-theme (电网储能, 光互连) and not a bucket name.

That membership is recoverable WITHOUT touching the shared parser.
`_find_all_tables` concatenates rows from both tables and each row carries
its own keys, so an ETF row has `赛道` and no `类型` while an Active row has
the reverse. A row carrying both, or neither, means the file's shape
changed -- and that is refused rather than guessed at, because a silently
misfiled row is exactly what this classification is supposed to prevent.

UNKNOWN TYPES ABORT THE WHOLE RUN. No `other` bucket, no skipping. The
source design says why: a silent catch-all costs more than a crash because
nobody notices it.

EXCLUSION IS BY `shares = 0`, NOT BY TYPE. One real row is `类型 = 🏦 蓝筹`
with zero shares and Status Watch. Excluding by "the type is one of the
watch types" reads as more semantic and files that row under blue_chip.

Run:  cd backend && uv run python ../scripts/backfill_ticker_buckets.py \
          --positions ../../personal/rwh-overlay/data/positions.md [--write]
"""

from __future__ import annotations

import argparse
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Optional

_BACKEND = Path(__file__).resolve().parent.parent / "backend"
_SCRIPTS = Path(__file__).resolve().parent
for _p in (str(_BACKEND), str(_SCRIPTS)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

try:
    from sqlalchemy.exc import OperationalError
    from sqlmodel import Session, create_engine, select

    from app.models import TickerBucket
except ImportError as exc:  # pragma: no cover - mirrors the sibling scripts
    raise SystemExit(
        f"{exc}\n\n"
        "This almost always means the working directory, not a missing "
        "package. scripts/ is not its own uv project -- it borrows "
        "backend/'s environment -- so it has to be run from there:\n\n"
        "    cd backend\n"
        "    uv run python ../scripts/backfill_ticker_buckets.py --help\n"
    ) from exc

from markdown_tables import _find_all_tables, _parse_tables


class BucketsUnusable(Exception):
    """The source file cannot be classified, so nothing is written."""


#: `类型` value -> bucket. `thematic` is deliberately absent: it is not a
#: type, it is membership of the ETF table.
TYPE_TO_BUCKET = {
    "宽基": "broad",
    "🏦 蓝筹": "blue_chip",
    "论文": "speculative",
    "CC": "speculative",
    "小仓": "speculative",
    "锁定": "locked",
    "信仰仓": "china",
    "3×ETF": "leveraged",
}

ETF_BUCKET = "thematic"


@dataclass
class Plan:
    assignments: dict[str, str] = field(default_factory=dict)
    #: Rows dropped for holding nothing. Counted rather than listed: on the
    #: real file there are dozens, and they are the ordinary case.
    skipped_zero_shares: int = 0


def _shares(raw: str) -> float:
    try:
        return float(str(raw).replace(",", "").strip() or 0)
    except ValueError as exc:
        raise BucketsUnusable(f"{raw!r} is not a share count") from exc


def plan_buckets(positions_path: Path) -> Plan:
    """Read both live tables and decide one bucket per ticker."""
    tables = _parse_tables(Path(positions_path).expanduser().read_text(encoding="utf-8"))
    # "Status" is what separates the two LIVE tables from Closed Positions,
    # which has "Closed Date" instead -- the same predicate the import
    # script uses, for the same reason.
    rows = _find_all_tables(tables, {"Ticker", "Account", "Shares", "Status"})
    if not rows:
        raise BucketsUnusable(
            f"no Active/ETF table found in {positions_path}. Both carry a "
            "Status column; the Closed table does not."
        )

    plan = Plan()
    for row in rows:
        has_type = "类型" in row
        has_theme = "赛道" in row
        if has_type == has_theme:
            # Both or neither: the file's shape changed. Guessing here is
            # how a row gets silently misfiled.
            raise BucketsUnusable(
                f"{row.get('Ticker')!r}: a row carries "
                f"{'both 类型 and 赛道' if has_type else 'neither 类型 nor 赛道'}. "
                "The Active table has 类型, the ETF table has 赛道, and one of "
                "the two is how a row's bucket is decided. Refusing to guess."
            )

        if _shares(row.get("Shares", 0)) == 0:
            # By share count, NOT by type. One real row is 🏦 蓝筹 -- a
            # mapped type -- with zero shares and Status Watch.
            plan.skipped_zero_shares += 1
            continue

        ticker = (row.get("Ticker") or "").strip().upper()
        if has_theme:
            bucket = ETF_BUCKET
        else:
            kind = (row.get("类型") or "").strip()
            if kind not in TYPE_TO_BUCKET:
                raise BucketsUnusable(
                    f"{ticker}: 类型 {kind!r} is not in the mapping, and there "
                    "is no catch-all bucket by design. Add it to "
                    "TYPE_TO_BUCKET or fix the row; nothing was written."
                )
            bucket = TYPE_TO_BUCKET[kind]

        if ticker in plan.assignments and plan.assignments[ticker] != bucket:
            # Not observed in the real file, and guarded anyway: the two
            # live tables are disjoint by construction, so a ticker in both
            # means one of them is wrong. Resolving it by iteration order
            # would be the one silent decision this script otherwise refuses
            # to make.
            raise BucketsUnusable(
                f"{ticker} appears in both live tables and would land in two "
                f"buckets ({plan.assignments[ticker]} and {bucket}). "
                "The Active and ETF tables are meant to be disjoint; "
                "nothing was written."
            )
        plan.assignments[ticker] = bucket
    return plan


def backfill_buckets(
    session: Session,
    *,
    positions_path: Path,
    write: bool = False,
    out: Callable[[str], None] = print,
    before_rollback: Optional[Callable[[], None]] = None,
) -> Plan:
    """Plan, report, apply, then commit or roll back."""
    plan = plan_buckets(positions_path)
    # Read before reporting: the counts below are the only script-side
    # evidence a re-run gives, and a report derived from positions.md alone
    # prints the same words on an empty database as on a filled one.
    existing = {b.ticker: b for b in session.exec(select(TickerBucket)).all()}
    _report(plan, existing=existing, write=write, out=out)

    for ticker, bucket in sorted(plan.assignments.items()):
        row = existing.get(ticker)
        if row is None:
            session.add(TickerBucket(ticker=ticker, bucket=bucket))
        else:
            row.bucket = bucket

    if before_rollback is not None:
        before_rollback()

    if write:
        session.commit()
    else:
        session.rollback()
    return plan


def _report(
    plan: Plan,
    *,
    existing: dict[str, TickerBucket],
    write: bool,
    out: Callable[[str], None],
) -> None:
    """Every assignment, before anything is committed.

    Order is the point: printed after the commit this would be a receipt
    rather than a check. `production-data-import` printed its account names
    after `session.commit()`, and the first real run showed a
    misclassification that was already in the database.
    """
    out("backfill ticker buckets — "
        + ("WRITING" if write else "dry run, nothing written"))
    out("")
    by_bucket: dict[str, list[str]] = {}
    for ticker, bucket in plan.assignments.items():
        by_bucket.setdefault(bucket, []).append(ticker)
    for bucket in sorted(by_bucket):
        members = " ".join(sorted(by_bucket[bucket]))
        out(f"  {bucket:<12} {len(by_bucket[bucket]):>2}  {members}")
    out("")
    out(f"{len(plan.assignments)} tickers in {len(by_bucket)} buckets, "
        f"{plan.skipped_zero_shares} rows skipped for holding nothing")
    # Equal buckets, not a present row. Judged by presence, a re-run after a
    # ticker was re-typed reports "already current" -- lying in the one
    # scenario this line exists to report on.
    same = sum(
        1
        for ticker, bucket in plan.assignments.items()
        if ticker in existing and existing[ticker].bucket == bucket
    )
    out(f"{len(plan.assignments) - same} 待写入，{same} 已是当前值")


def main(argv: Optional[list[str]] = None) -> int:
    # Explicit: bucket sources and tickers include Chinese, and this runs on
    # a Windows console. Without it the failure is a UnicodeEncodeError
    # raised from print -- after the plan is computed, so it reads as a
    # parsing problem rather than a terminal one.
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    parser = argparse.ArgumentParser(
        description=(
            "Fill ticker_buckets from positions.md's Active and ETF tables. "
            "Dry run unless --write."
        )
    )
    parser.add_argument("--positions", required=True, help="path to positions.md")
    parser.add_argument(
        "--write", action="store_true",
        help="Commit. Without it the whole write path runs and is rolled back.",
    )
    args = parser.parse_args(argv)

    from reconcile_cost_basis import _database_url, describe_database

    url = _database_url()
    print(f"database: {describe_database(url)}")
    print("")
    try:
        engine = create_engine(url)
        with Session(engine) as session:
            try:
                backfill_buckets(
                    session,
                    positions_path=Path(args.positions).expanduser(),
                    write=args.write,
                )
            except BucketsUnusable as exc:
                session.rollback()
                raise SystemExit(str(exc)) from exc
    except OperationalError as exc:
        from reconcile_cost_basis import explain_connection_failure

        raise SystemExit(explain_connection_failure(url, exc)) from exc

    if not args.write:
        print("")
        print("Nothing was written. Re-run with --write to commit.")
    return 0


if __name__ == "__main__":  # pragma: no cover - exercised via subprocess
    raise SystemExit(main())
