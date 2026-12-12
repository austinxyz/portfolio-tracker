"""Write the reconciliation sheet's figures into lots.avg_cost.

WRITES TO THE DATABASE, and only with --write. Dry run by default, and the
dry run walks the whole write path before rolling back rather than returning
early -- a dry run that adds nothing satisfies "the tables did not change"
while hiding every conflict that only surfaces on the real run.

WHY THIS EXISTS. On 2026-08-17 thirty-three lots were corrected by hand: SQL
generated from the sheet, pasted into the Supabase editor, the file thrown
away. The brokers' figures move a few times a year, so this happens again --
and that run left nothing in the database saying which values had been
checked. 0011 added the two columns; this fills them.

Kept OUT of reconcile_cost_basis.py on purpose. That script's first line is
NEVER WRITES TO THE DATABASE, and that promise is why it can be run over and
over while reading production. It supplies the reader here; it does not grow
a writer.

INVOCATION:

    cd backend && uv run python ../scripts/apply_broker_costs.py \\
        --user-id <sub> --broker-costs <sheet.csv> \\
        --expected-rows 33 --expected-cost-delta -7241.96 [--write]

BOTH assertions, and they are not redundant. The row count catches a sheet
that lost rows, or account names that stopped matching -- and a row dropping
out of the run reads exactly like a row nobody filled in. The cost delta
catches the opposite failure: the right number of rows, the wrong values
moved. Its expected value comes from the caller's own arithmetic, never from
anything this script computed, which is what makes it capable of failing.
"""

from __future__ import annotations

import argparse
import os
import sys
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Callable, Optional

_BACKEND = Path(__file__).resolve().parent.parent / "backend"
if str(_BACKEND) not in sys.path:
    sys.path.insert(0, str(_BACKEND))

try:
    from sqlalchemy.exc import OperationalError
    from sqlmodel import Session, create_engine, select

    from app.models import Account, Lot, LotStatus
except ImportError as exc:  # pragma: no cover - mirrors reconcile_cost_basis
    raise SystemExit(
        f"{exc}\n\n"
        "This almost always means the working directory, not a missing "
        "package. scripts/ is not its own uv project -- it borrows "
        "backend/'s environment -- so it has to be run from there:\n\n"
        "    cd backend\n"
        "    uv run python ../scripts/apply_broker_costs.py --help\n"
    ) from exc


class BrokerCostsRejected(Exception):
    """The run was refused, and nothing was written."""


@dataclass
class Change:
    ticker: str
    account: str
    shares: float
    old_cost: Optional[float]
    new_cost: float
    old_source: Optional[str]
    new_source: str

    @property
    def cost_delta(self) -> float:
        """Dollars of cost basis this row moves -- shares-weighted.

        Not the per-share move. The caller's expected figure is computed
        from the position (shares x per-share move, e.g. 1,500 x $2.7620 =
        $4,143.00), and a per-share comparison would accept an
        implementation that never multiplied by the share count at all.

        A lot with no previous cost contributes its whole new basis: there
        was nothing there before, so all of it is new.
        """
        return self.shares * (self.new_cost - (self.old_cost or 0.0))


@dataclass
class Plan:
    changes: list[Change] = field(default_factory=list)
    #: Sheet rows naming a lot this database does not have. Reported, never
    #: created: a row keyed to no lot reconciles against nothing.
    unmatched: list[tuple[str, str]] = field(default_factory=list)

    @property
    def cost_delta(self) -> float:
        return sum(c.cost_delta for c in self.changes)


def _report(plan: Plan, *, write: bool, out: Callable[[str], None]) -> None:
    """Every row, before anything is committed.

    Order is the point, not the content: printed after the commit this would
    be a receipt rather than a check. `production-data-import` printed its
    account names and tax types after `session.commit()`, and the first real
    run showed a misclassification that was already in the database with no
    delete endpoint to undo it.

    Old value and old provenance are both shown. A row moving from
    `markdown` to `broker_sheet` without its value changing is the ordinary
    case on the first run, and it has to be visible as something that
    happened rather than as a no-op.
    """
    out("apply broker costs — " + ("WRITING" if write else "dry run, nothing written"))
    out("")
    out(f"{'ticker':<8} {'account':<24} {'shares':>12} "
        f"{'cost':>22} {'provenance':>34}")
    for c in sorted(plan.changes, key=lambda c: (c.account, c.ticker)):
        moved = "" if c.old_cost is not None and abs(c.new_cost - c.old_cost) < 5e-5 else "  <-- value moves"
        out(
            f"{c.ticker:<8} {c.account:<24} {c.shares:>12,.4f} "
            f"{'—' if c.old_cost is None else format(c.old_cost, ',.4f'):>10} -> "
            f"{c.new_cost:>10,.4f} "
            f"{(c.old_source or '—'):>16} -> {c.new_source:<16}{moved}"
        )
    out("")
    out(f"{len(plan.changes)} lots, {plan.cost_delta:,.2f} of cost basis moved")
    if plan.unmatched:
        # Named, not counted. The likeliest cause is an account name that
        # stopped matching, and that reads exactly like a row nobody filled in.
        out("")
        out(f"{len(plan.unmatched)} sheet rows matched NO lot and were skipped:")
        for ticker, account in plan.unmatched:
            out(f"  {ticker} in {account}")


def apply_broker_costs(
    session: Session,
    *,
    user_id: str,
    costs: dict[tuple[str, str], float],
    sources: dict[tuple[str, str], str],
    today: date,
    write: bool = False,
    out: Callable[[str], None] = print,
    before_rollback: Optional[Callable[[], None]] = None,
    expected_rows: Optional[int] = None,
    expected_cost_delta: Optional[float] = None,
) -> Plan:
    """Plan, report, apply, then commit or roll back."""
    names = {
        a.id: a.name
        for a in session.exec(select(Account).where(Account.user_id == user_id)).all()
    }
    lots = {
        (lot.ticker, names.get(lot.account_id, "?")): lot
        for lot in session.exec(
            select(Lot).where(Lot.user_id == user_id, Lot.status == LotStatus.active)
        ).all()
    }

    plan = Plan()
    touched: list[tuple[Lot, Change]] = []
    for key, new_cost in costs.items():
        lot = lots.get(key)
        if lot is None:
            plan.unmatched.append(key)
            continue
        change = Change(
            ticker=key[0],
            account=key[1],
            shares=float(lot.current_shares),
            old_cost=None if lot.avg_cost is None else float(lot.avg_cost),
            new_cost=new_cost,
            old_source=lot.avg_cost_source,
            new_source=sources[key],
        )
        plan.changes.append(change)
        touched.append((lot, change))

    # Both assertions before a single value is assigned. Checking after
    # would leave a rejected run with the objects already mutated, and a
    # caller that swallowed the exception would commit them.
    if expected_rows is not None and len(plan.changes) != expected_rows:
        raise BrokerCostsRejected(
            f"the sheet matched {len(plan.changes)} lots, not the "
            f"{expected_rows} expected. Nothing was written. "
            f"{len(plan.unmatched)} sheet rows matched no lot"
            + (f": {plan.unmatched}" if plan.unmatched else ".")
        )
    if expected_cost_delta is not None:
        delta = plan.cost_delta
        if abs(delta - expected_cost_delta) > 0.01:
            raise BrokerCostsRejected(
                f"this run moves {delta:,.2f} of cost basis, not the "
                f"{expected_cost_delta:,.2f} expected. Nothing was written. "
                "The figure is shares-weighted dollars across every matched "
                "lot -- not a per-share move and not a row count."
            )

    _report(plan, write=write, out=out)

    for lot, change in touched:
        lot.avg_cost = change.new_cost
        lot.avg_cost_source = change.new_source
        lot.avg_cost_as_of = today

    if before_rollback is not None:
        before_rollback()

    if write:
        session.commit()
    else:
        session.rollback()
    return plan


def main(argv: Optional[list[str]] = None) -> int:
    # Explicit, because the account names and the em dash in the report are
    # not cp1252 and this runs on a Windows console. Without it the failure
    # is a UnicodeEncodeError raised from print -- after the plan is already
    # computed, so it reads as a query problem rather than a terminal one.
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    # Imported here, not at module scope: reconcile_cost_basis exits the
    # process with an explanation when its own imports fail, and doing that
    # at import time would make --help unusable.
    from reconcile_cost_basis import (
        BrokerCostsUnusable,
        _database_url,
        describe_database,
        read_broker_basis_sources,
        read_broker_costs,
    )

    parser = argparse.ArgumentParser(
        description=(
            "Write a reconciliation sheet's broker_avg_cost into lots.avg_cost, "
            "recording where each figure came from. Dry run unless --write."
        )
    )
    parser.add_argument(
        "--user-id",
        default=os.environ.get("RECONCILE_USER_ID", "owner"),
        help="user_id whose lots to write (default: owner)",
    )
    parser.add_argument(
        "--broker-costs", required=True, metavar="CSV",
        help="the reconciliation sheet: ticker,account,broker_avg_cost[,broker_shares][,basis_source]",
    )
    parser.add_argument(
        "--expected-rows", type=int, default=None,
        help=(
            "How many lots the sheet should match. Catches a sheet that lost "
            "rows, and account names that stopped matching -- a row dropping "
            "out of the run reads exactly like a row nobody filled in."
        ),
    )
    parser.add_argument(
        "--expected-cost-delta", type=float, default=None,
        help=(
            "Shares-weighted dollars of cost basis this run should move. "
            "Compute it yourself from the positions; catches the right number "
            "of rows with the wrong values moved, which the row count cannot see."
        ),
    )
    parser.add_argument(
        "--write", action="store_true",
        help="Commit. Without it the whole write path runs and is rolled back.",
    )
    args = parser.parse_args(argv)

    try:
        costs = read_broker_costs(args.broker_costs)
        sources = read_broker_basis_sources(args.broker_costs)
    except BrokerCostsUnusable as exc:
        raise SystemExit(str(exc)) from exc

    url = _database_url()
    print(f"database: {describe_database(url)}")
    print("")
    try:
        engine = create_engine(url)
        with Session(engine) as session:
            try:
                apply_broker_costs(
                    session,
                    user_id=args.user_id,
                    costs=costs,
                    sources=sources,
                    today=date.today(),
                    write=args.write,
                    expected_rows=args.expected_rows,
                    expected_cost_delta=args.expected_cost_delta,
                )
            except BrokerCostsRejected as exc:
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
