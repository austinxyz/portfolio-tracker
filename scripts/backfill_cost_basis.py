"""Fill in the cost basis behind historical sales, once.

INVOCATION (there is a test that runs exactly this, because the last
script's documented invocation did not work at all):

    cd backend && uv run python ../scripts/backfill_cost_basis.py \
        --user-id <sub> --positions <path to positions.md> --expected-rows <N>

Add --write to commit.

--positions is optional only because a database with no orphaned sales does
not need it. If any sale has no acquisition record here, the run refuses
rather than reporting it as absent from a file it never opened.

DRY-RUN IS THE DEFAULT. `--write` is the only thing that commits. The
dry-run walks the entire write path and then rolls back, rather than
returning early -- otherwise the first uniqueness or constraint failure
surfaces during the real run, when there is no dry-run left to catch it.

Every figure written carries a source, because after this runs the column
holds values of three different reliabilities that are otherwise
indistinguishable:

    replayed  computed forward from this database's own ledger. Exact.
    unwound   solved backwards from the lot's stored avg_cost. AN ESTIMATE,
              and a mixed-method one -- see scripts/cost_basis.py.
    imported  the broker's own figure, taken from positions.md. FIFO, not
              this app's average cost.

'recorded' rows -- captured by record_trade as the sale happened -- are
never touched. Only rows where cost_basis_per_share IS NULL are written, so
running this twice writes nothing the second time.

TO UNDO. There is deliberately no --undo flag: that would be a code path
nobody exercises until the day it matters. The statement is UNDO_SQL below,
and a test runs it.
"""

from __future__ import annotations

import argparse
import math
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Sequence

# Before importing app.*, and that placement is the whole point. Running this
# file directly puts scripts/ on sys.path and nothing else -- the working
# directory is NOT added -- so `import app.models` fails even when invoked
# from backend/ exactly as documented above. The previous script in this repo
# shipped with that defect and 28 green tests, because every one of them went
# through a conftest that had already fixed sys.path up.
_BACKEND = Path(__file__).resolve().parent.parent / "backend"
if str(_BACKEND) not in sys.path:
    sys.path.insert(0, str(_BACKEND))

from sqlalchemy import text
from sqlmodel import Session, create_engine, select

from app.models import Account, Lot, Trade, TradeAction

from closed_positions import (
    ClosedPosition,
    ClosedPositionsUnusable,
    index_closed_positions,
    read_closed_positions,
)
from cost_basis import UnwindNotSelfConsistent, replay_sale_costs, solve_opening_cost

_EPS = 1e-9


class ExternalSourceRequired(Exception):
    """A sale needs positions.md and the run was not given it.

    Raised rather than filed under "left NULL". Those two produce the same
    line and the same count, but one is a decision and the other is a
    forgotten argument -- and the line would claim the file holds no
    matching row when the file was never opened. That is the silent
    degradation D5 exists to stop, with the added twist that the output
    asserts something untrue about a file it did not read.
    """

# Cannot touch 'recorded': those are the only figures observed as they
# happened, and nothing else can reconstruct them.
UNDO_SQL = text(
    "update trades set cost_basis_per_share = null, cost_basis_source = null "
    "where cost_basis_source in ('replayed','unwound','imported')"
)


@dataclass
class Plan:
    """What the run intends to do, in the four categories it reports.

    The two defect lists are separate on purpose (D6). They have different
    causes and different fixes, and a single "problems" bucket makes both
    read as the same shrug.
    """

    to_write: list[str] = field(default_factory=list)
    left_null: list[str] = field(default_factory=list)
    # The ledger is present but does not reconcile -- some trade is missing.
    defects_incomplete: list[str] = field(default_factory=list)
    # A markdown row matching no sale in the database. This means the whole
    # position was never imported, and skipping it is what hides that.
    defects_markdown_only: list[str] = field(default_factory=list)


def _label(lot: Lot, account_name: str, trade: Trade | None = None) -> str:
    base = f"{lot.ticker} | {account_name}"
    return f"{base} | {trade.trade_date.isoformat()}" if trade is not None else base


def _ledger(session: Session, lot: Lot) -> list[Trade]:
    """This lot's trades in the order they happened.

    Ordered by created_at as well as trade_date: two trades on one day are
    common, and their relative order changes the average cost a sale between
    them sees.
    """
    rows = session.exec(select(Trade).where(Trade.lot_id == lot.id)).all()
    return sorted(rows, key=lambda t: (t.trade_date, t.created_at))


def _has_acquisition(lot: Lot, ledger: Sequence[Trade]) -> bool:
    if lot.opening_shares and lot.opening_shares > _EPS:
        return True
    return any(t.action is TradeAction.buy for t in ledger)


def plan_backfill(
    session: Session,
    *,
    user_id: str,
    closed_rows: Sequence[ClosedPosition] | None = None,
    expected_imports: int | None = None,
) -> tuple[Plan, list[tuple[Trade, float, str]]]:
    """Work out every fill without touching anything.

    Returns the human-facing plan and the fills to apply, kept apart so the
    report can be printed before a single object is mutated.

    `closed_rows=None` means positions.md was never read; `[]` means it was
    read and holds nothing relevant. The distinction is load-bearing -- see
    ExternalSourceRequired.

    `expected_imports` is how many sales the caller counted on being able to
    fill from the markdown when it planned the run. Fewer means the file or
    the database moved underneath that plan, and "filled 16" and "filled 10"
    read identically in the output -- nobody counts the lines. So a
    shortfall refuses the whole run and names what did not line up.
    """
    plan = Plan()
    fills: list[tuple[Trade, float, str]] = []
    rows = list(closed_rows) if closed_rows is not None else []
    # Through the shared index, not an inline scan: the duplicate check lives
    # there, and a second matcher here would quietly take the first of two
    # rows that this one refuses.
    by_key = index_closed_positions(rows)

    accounts = {
        a.id: a.name
        for a in session.exec(select(Account).where(Account.user_id == user_id)).all()
    }
    lots = session.exec(select(Lot).where(Lot.user_id == user_id)).all()
    ordered = sorted(lots, key=lambda x: (x.ticker, str(x.account_id)))
    ledgers = {lot.id: _ledger(session, lot) for lot in ordered}

    # Every sale this database holds, collected before any of them are
    # considered for filling.
    #
    # The definition matters and an earlier version got it backwards: it
    # collected only the sales it filled FROM markdown this run, so on a
    # second run -- when those sales already have a cost basis and their lot
    # is skipped whole -- every previously imported row was reported as
    # "matches no sale in this database". That is a false alarm in the one
    # section written to be believed, and it appears exactly when the
    # operator re-runs the dry run to check the first run.
    db_sale_keys = {
        (lot.ticker.upper(), t.trade_date.isoformat())
        for lot in ordered
        for t in ledgers[lot.id]
        if t.action is TradeAction.sell
    }

    for lot in ordered:
        account_name = accounts.get(lot.account_id, "?")
        ledger = ledgers[lot.id]
        pending = [
            t
            for t in ledger
            if t.action is TradeAction.sell and t.cost_basis_per_share is None
        ]
        if not pending:
            continue

        if not _has_acquisition(lot, ledger):
            # Nothing in this database says how the shares were obtained, so
            # the figure has to come from outside or not at all.
            if closed_rows is None:
                raise ExternalSourceRequired(
                    f"{_label(lot, account_name)} has sales with no acquisition record in "
                    "this database, so its cost basis can only come from positions.md -- "
                    "pass --positions. Without it these sales would be reported as "
                    '"no matching row in positions.md", which is a claim about a file '
                    "this run never opened."
                )
            for t in pending:
                key = (lot.ticker.upper(), t.trade_date.isoformat())
                hit = by_key.get(key)
                if hit is None:
                    plan.left_null.append(
                        f"{_label(lot, account_name, t)} — no acquisition record in this "
                        "database and no matching row in positions.md"
                    )
                else:
                    fills.append((t, hit.avg_cost, "imported"))
                    plan.to_write.append(
                        f"{_label(lot, account_name, t)} — {hit.avg_cost:.4f} (imported: "
                        "the broker's figure, FIFO basis)"
                    )
            continue

        opening_cost = lot.opening_cost_per_share
        source = "replayed"
        if lot.opening_shares and lot.opening_shares > _EPS and (
            opening_cost is None or not math.isfinite(opening_cost) or opening_cost <= 0
        ):
            # Shares carried in from before the ledger, at an unknown cost.
            try:
                opening_cost = solve_opening_cost(
                    opening_shares=lot.opening_shares,
                    trades=[(t.action.value, t.shares, t.price) for t in ledger],
                    final_avg_cost=lot.avg_cost if lot.avg_cost is not None else float("nan"),
                    final_shares=lot.current_shares,
                )
            except UnwindNotSelfConsistent as exc:
                plan.defects_incomplete.append(f"{_label(lot, account_name)} — {exc}")
                continue
            source = "unwound"

        replay_shares = lot.opening_shares or 0.0
        walked = replay_shares + sum(
            t.shares if t.action is TradeAction.buy else -t.shares for t in ledger
        )
        if abs(walked - lot.current_shares) > 1e-4:
            plan.defects_incomplete.append(
                f"{_label(lot, account_name)} — the ledger replays to {walked:.4f} shares "
                f"but the lot holds {lot.current_shares:.4f}; a trade is missing, so any "
                "cost computed from it would describe a different position"
            )
            continue

        costs = replay_sale_costs(
            opening_shares=replay_shares,
            opening_cost=opening_cost or 0.0,
            trades=[(t.action.value, t.shares, t.price) for t in ledger],
        )
        sells = [t for t in ledger if t.action is TradeAction.sell]
        for t, cost in zip(sells, costs):
            if t.cost_basis_per_share is not None:
                continue  # already recorded; never overwritten
            fills.append((t, cost, source))
            plan.to_write.append(f"{_label(lot, account_name, t)} — {cost:.4f} ({source})")

    for r in rows:
        key = (r.ticker.upper(), r.sell_date.isoformat())
        if key not in db_sale_keys:
            plan.defects_markdown_only.append(
                f"{r.ticker} | {r.account} | {r.sell_date.isoformat()} — recorded in "
                "positions.md but matches no sale in this database, which means the "
                "position was never imported at all"
            )

    if expected_imports is not None:
        got = sum(1 for _, _, src in fills if src == "imported")
        if got != expected_imports:
            raise ClosedPositionsUnusable(
                f"expected to fill {expected_imports} sales from positions.md but "
                f"matched {got}. Sales with no markdown row: "
                f"{plan.left_null or 'none'}. Markdown rows matching no sale: "
                f"{plan.defects_markdown_only or 'none'}. Nothing was written."
            )

    return plan, fills


def _report(plan: Plan, *, write: bool, out: Callable[[str], None]) -> None:
    out("=== will be filled in ===" if write else "=== would be filled in (dry run) ===")
    for line in plan.to_write or ["(none)"]:
        out(f"  {line}")
    out("=== left NULL by decision ===")
    for line in plan.left_null or ["(none)"]:
        out(f"  {line}")
    out("=== data defects: incomplete ledger ===")
    for line in plan.defects_incomplete or ["(none)"]:
        out(f"  {line}")
    out("=== data defects: recorded in positions.md, absent from this database ===")
    for line in plan.defects_markdown_only or ["(none)"]:
        out(f"  {line}")
    out(
        f"{len(plan.to_write)} to fill, {len(plan.left_null)} left NULL, "
        f"{len(plan.defects_incomplete) + len(plan.defects_markdown_only)} defects"
    )


def backfill(
    session: Session,
    *,
    user_id: str,
    closed_rows: Sequence[ClosedPosition] | None = None,
    expected_imports: int | None = None,
    write: bool = False,
    out: Callable[[str], None] = print,
) -> Plan:
    """Plan, report, apply, then commit or roll back.

    The report is emitted BEFORE the objects are mutated and well before
    commit. `production-data-import` printed after commit; the first real run
    showed a wrong value and the row was already in, with no delete endpoint
    to take it back out.
    """
    plan, fills = plan_backfill(
        session,
        user_id=user_id,
        closed_rows=closed_rows,
        expected_imports=expected_imports,
    )
    _report(plan, write=write, out=out)

    for trade, cost, source in fills:
        trade.cost_basis_per_share = cost
        trade.cost_basis_source = source
        session.add(trade)

    if write:
        session.commit()
    else:
        # Deliberately after the objects are staged: rolling back an empty
        # session would defer every constraint failure to the real run.
        session.rollback()
    return plan


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Backfill cost_basis_per_share on historical sales (dry run by default).",
    )
    parser.add_argument("--user-id", required=True, help="the sub claim of the JWT")
    parser.add_argument(
        "--positions",
        type=str,
        default=None,
        help="path to positions.md; required only for sales with no acquisition record",
    )
    parser.add_argument(
        "--expected-rows",
        type=int,
        default=None,
        help="closed-position rows counted when the run was planned; a mismatch aborts",
    )
    parser.add_argument(
        "--expected-imports",
        type=int,
        default=None,
        help="how many sales you counted on filling from positions.md; a shortfall "
             "refuses the run rather than filling fewer",
    )
    parser.add_argument(
        "--write",
        action="store_true",
        help="commit. Without this the whole write path runs and is then rolled back.",
    )
    return parser


def _settings_database_url() -> str:
    """Read DATABASE_URL lazily so --help works without one."""
    from app.config import settings

    return settings.database_url


def main(argv: list[str] | None = None) -> int:
    # The report carries em dashes and account names that a Windows console
    # (cp1252 by default) cannot encode, and the failure is a
    # UnicodeEncodeError from inside print -- after the plan is built, so it
    # looks like the backfill crashed rather than the terminal. This machine
    # is the one the operator actually runs it on.
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            reconfigure(encoding="utf-8", errors="replace")

    args = build_parser().parse_args(argv)
    rows: list[ClosedPosition] | None = None
    if args.positions:
        try:
            rows = read_closed_positions(args.positions, expected_rows=args.expected_rows)
        except ClosedPositionsUnusable as exc:
            # Same treatment as ExternalSourceRequired below: an expected
            # refusal, not a crash. A traceback here buries the one line
            # saying which row of which file is the problem.
            print(f"refusing to run: {exc}")
            return 1

    engine = create_engine(_settings_database_url())
    with Session(engine) as session:
        try:
            backfill(
                session,
                user_id=args.user_id,
                closed_rows=rows,
                expected_imports=args.expected_imports,
                write=args.write,
            )
        except (ExternalSourceRequired, ClosedPositionsUnusable) as exc:
            # An expected outcome, not a crash: a traceback would bury the
            # one line that says which flag is missing.
            print(f"refusing to run: {exc}")
            return 1
    if not args.write:
        print("dry run: nothing was written. Re-run with --write to commit.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
