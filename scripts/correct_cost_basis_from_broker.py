"""Replace a year-start mark with the broker's acquisition cost.

INVOCATION (a test runs exactly this, via subprocess):

    cd backend && uv run python ../scripts/correct_cost_basis_from_broker.py \\
        --user-id <sub> --account "<the name IN THIS DATABASE>" \\
        --format chase --broker chase \\
        --gain-loss <path to realizedGainOrLoss.csv> \\
        --expected-rows 35 --expected-total -2534.80

`--expected-total` is the REALISED total printed on the statement (proceeds
minus cost, in the broker's terms) -- not this ledger's realised figure,
which uses this ledger's price, share count and fees.

Add --write to commit. Dry run by default, and it walks the whole write path
before rolling back rather than returning early.

--format and --broker are separate arguments because they answer different
questions: what shape the file is in, and whose figures are inside it. A
broker can change its export format without becoming a different broker.

--account takes the name as it appears IN THIS DATABASE, which is not
necessarily what the statement calls the account -- Chase's export says
"Self-Directed". A previous run of this script lost time to `E*TRADE`
versus `ETRADE`; the script refuses an unknown name rather than matching
loosely.

BOTH --expected-rows and --expected-total, and they are not redundant. The
row count catches an export that changed shape. The total catches a parser
reading the WRONG COLUMN, which the row count cannot see -- and every
wrong-column reading available in these files overstates the gain while
producing a perfectly ordinary number.

WHY THIS EXISTS. Twelve lots were imported with a year-start statement value
standing in for an acquisition cost nobody had, so `lots.avg_cost` for them
is a market mark. `backfill_cost_basis` then replayed sales against it,
which makes those realised figures an ANNUAL basis wearing the name of an
acquisition cost. For EBAY | ETRADE the broker's Gain & Loss statement
supplies the real one, and the difference is not small: the sales currently
read about $9.4k of gain where the tax basis gives about $25.7k.

WHAT THIS DOES NOT DO. It corrects sales. The export is a disposal report,
so the shares still held keep their year-start mark and `lots.avg_cost` is
untouched — unrealised P&L for this position still means "since the start
of the year". Saying so in the reconciliation output is deliberate: "EBAY is
fixed" is the obvious wrong reading.

ORDER. Run this AFTER seed_annual_baselines. Correcting the cost column does
not itself destroy the year-start mark, but leaving the mark's only copies
in lots.opening_cost_per_share and a markdown file this repo does not own is
the timing dependency annual_baselines was introduced to remove.

TO UNDO:

    update trades set cost_basis_per_share = null, cost_basis_source = null
     where cost_basis_source = 'broker_gl';

then re-run backfill_cost_basis.py to put those sales back on 'replayed'.
"""

from __future__ import annotations

import argparse
import math
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Sequence

# Before importing app.*: running this file directly puts scripts/ on
# sys.path and nothing else -- the working directory is NOT added.
_BACKEND = Path(__file__).resolve().parent.parent / "backend"
if str(_BACKEND) not in sys.path:
    sys.path.insert(0, str(_BACKEND))

from sqlmodel import Session, create_engine, select

from app.models import Account, Lot, Trade, TradeAction

from broker_readers import (
    READERS,
    BrokerGLUnusable,
    GainLossRow,
    term_mismatches,
    total_realized,
    weighted_by_sale_date,
)

SOURCE = "broker_gl"

# Two decimals in every export, and thirty-five rows of float addition drift
# far below a cent. A wrong column is out by orders of magnitude, so nothing
# in between needs to be distinguished.
#
# rel_tol=0 deliberately: a relative tolerance grows with the total, so the
# larger the import the more it would forgive -- exactly backwards.
TOTAL_TOLERANCE = 0.01


def assert_expected_rows(
    rows: Sequence[GainLossRow], *, expected_rows: int | None
) -> None:
    """What the caller counted when it planned the run.

    Catches the export CHANGING SHAPE between planning and running. It
    cannot catch a wrong column -- the count is identical either way -- and
    a test exists purely to demonstrate that, so nobody concludes the two
    assertions are one.
    """
    if expected_rows is not None and len(rows) != expected_rows:
        raise BrokerGLUnusable(
            f"expected {expected_rows} disposal rows but parsed {len(rows)}; "
            "the export changed since this run was planned, so the "
            "reconciliation it was based on no longer holds"
        )


def assert_expected_total(
    rows: Sequence[GainLossRow], *, expected_total: float | None
) -> None:
    """The total cost the caller read off the broker's own statement.

    THIS IS THE ONE THAT CATCHES A WRONG COLUMN. Every wrong-column reading
    available in these exports overstates the gain, produces an entirely
    ordinary positive number, and leaves the row count untouched -- which is
    what the E*TRADE import risked and what nothing then could have caught.

    REALISED P&L, in the broker's own terms -- proceeds minus cost across
    every row. That is the figure printed on the statement and the one the
    runbook tells the owner to copy (-2534.80 for the Chase run).

    A cost total would be defensible in isolation: cost is all this importer
    writes. It would also reject every run made by following the documented
    command, and a definition mismatch discovered at that moment is
    indistinguishable from the parser being broken.

    Not comparable to this ledger's own realised figure, which uses this
    ledger's price, share count and fees -- and on DIS the share counts do
    not even agree.
    """
    if expected_total is None:
        return
    actual = total_realized(rows)
    if not math.isclose(actual, expected_total, rel_tol=0, abs_tol=TOTAL_TOLERANCE):
        raise BrokerGLUnusable(
            f"expected a realised total of {expected_total:,.2f} but the parsed "
            f"rows come to {actual:,.2f}. "
            "The row count can be right while the wrong "
            "column is being read -- and a wrong column here produces a "
            "perfectly ordinary number. Nothing was written."
        )


@dataclass
class Plan:
    to_correct: list[str] = field(default_factory=list)
    already_corrected: list[str] = field(default_factory=list)
    # Broker rows that match no sale here. Reported, never skipped: a row
    # here means the disposal is absent from this database entirely.
    unmatched_broker_dates: list[str] = field(default_factory=list)
    # Sales whose basis MOVED: how much the realised total shifts.
    realized_delta: float = 0.0
    # Sales where the broker counted different shares than this ledger did.
    # Reported, never reconciled: the weighted cost per share is still right
    # (it is a unit price), but anything multiplied by shares is not. DIS is
    # the real instance -- Chase has 40.9551 shares where this ledger
    # replays to 40.6873, because a buy is missing from the ledger.
    share_count_disagreements: list[str] = field(default_factory=list)
    # Lots where the broker's own term column contradicts the dates. The
    # dates win; this is only so the disagreement is visible.
    term_disagreements: list[str] = field(default_factory=list)
    # Rows the reader could not turn into a usable lot -- Fidelity's written
    # `$0.00` costs, principally. Counted and printed rather than dropped:
    # a silent exclusion and a silent acceptance look identical in a report
    # that mentions neither.
    refused_rows: list[str] = field(default_factory=list)
    # Sales that had NO basis and now have one. Kept apart on purpose: a
    # NULL -> figure transition is not a delta of zero, it adds a whole sale
    # to a total that previously excluded it, and reporting the two as one
    # number says +0.00 while the taxable total jumps.
    newly_computable: int = 0
    newly_computable_pnl: float = 0.0


def plan_corrections(
    session: Session,
    *,
    user_id: str,
    account_name: str,
    rows: Sequence[GainLossRow],
) -> tuple[Plan, list[tuple[Trade, float]]]:
    """Work out every correction without touching anything."""
    plan = Plan()
    fixes: list[tuple[Trade, float]] = []

    account = session.exec(
        select(Account).where(Account.user_id == user_id, Account.name == account_name)
    ).first()
    if account is None:
        raise BrokerGLUnusable(
            f"no account named {account_name!r} for this user; the export cannot be "
            "attributed to a position and nothing was written"
        )

    by_key = weighted_by_sale_date(rows)
    shares_by_key: dict[tuple[str, str], float] = {}
    for row in rows:
        key = (row.ticker, row.sell_date.isoformat())
        shares_by_key[key] = shares_by_key.get(key, 0.0) + row.quantity
    plan.term_disagreements.extend(term_mismatches(rows))
    lots = session.exec(
        select(Lot).where(Lot.user_id == user_id, Lot.account_id == account.id)
    ).all()

    matched: set[tuple[str, str]] = set()
    for lot in sorted(lots, key=lambda x: x.ticker):
        sells = [
            t
            for t in session.exec(select(Trade).where(Trade.lot_id == lot.id)).all()
            if t.action is TradeAction.sell
        ]
        for t in sells:
            key = (lot.ticker.upper(), t.trade_date.isoformat())
            if key not in by_key:
                continue
            matched.add(key)
            new_cost = by_key[key]
            label = f"{lot.ticker} | {account_name} | {t.trade_date.isoformat()}"

            if t.cost_basis_source == SOURCE:
                plan.already_corrected.append(label)
                continue

            broker_shares = shares_by_key.get(key)
            if broker_shares is not None and not math.isclose(
                broker_shares, t.shares, rel_tol=0, abs_tol=1e-4
            ):
                # Not reconciled, not corrected, not silently averaged away.
                # The unit cost is unaffected; anything multiplied by shares
                # is, and only a person looking at both numbers can decide
                # which side is missing a trade.
                plan.share_count_disagreements.append(
                    f"{label} — share count: broker {broker_shares:g}, this "
                    f"ledger {t.shares:g} (difference "
                    f"{broker_shares - t.shares:+g}). The cost per share is a "
                    "unit price and is unaffected; totals computed from shares "
                    "are not. Not corrected here."
                )

            old = t.cost_basis_per_share
            fixes.append((t, new_cost))
            plan.to_correct.append(
                f"{label} — {('%.4f' % old) if old is not None else 'NULL'} → "
                f"{new_cost:.4f} ({t.shares:g} shares)"
            )
            if old is not None:
                plan.realized_delta += (old - new_cost) * t.shares
            else:
                plan.newly_computable += 1
                plan.newly_computable_pnl += (
                    t.price * t.shares - (t.fees or 0.0) - new_cost * t.shares
                )

    for key in sorted(by_key):
        if key not in matched:
            plan.unmatched_broker_dates.append(
                f"{key[0]} {key[1]} — in the export but matches no sale in this "
                "database, which means that disposal was never imported"
            )

    return plan, fixes


def _report(plan: Plan, *, write: bool, out: Callable[[str], None]) -> None:
    out("=== will be corrected ===" if write else "=== would be corrected (dry run) ===")
    for line in plan.to_correct or ["(none)"]:
        out(f"  {line}")
    out("=== already on the broker's figure ===")
    for line in plan.already_corrected or ["(none)"]:
        out(f"  {line}")
    out("=== in the export, absent from this database ===")
    for line in plan.unmatched_broker_dates or ["(none)"]:
        out(f"  {line}")
    if plan.share_count_disagreements:
        out("=== the broker and this ledger counted different shares ===")
        for line in plan.share_count_disagreements:
            out(f"  {line}")
    if plan.term_disagreements:
        out("=== the broker's own short/long column disagrees with the dates ===")
        for line in plan.term_disagreements:
            out(f"  {line}")
    if plan.refused_rows:
        out("=== rows refused, and therefore NOT imported ===")
        for line in plan.refused_rows:
            out(f"  {line}")
    out(f"realised P&L moves by {plan.realized_delta:+,.2f} on sales that "
        f"already had a basis")
    if plan.newly_computable:
        out(
            f"and {plan.newly_computable} sale(s) that had NO basis become "
            f"computable, adding {plan.newly_computable_pnl:+,.2f} to the realised "
            "total -- those were excluded from it entirely before"
        )
    # The obvious wrong reading of the lines above is "this position is now
    # correct". It is not: the export covers disposals, so whatever is still
    # held keeps its year-start mark.
    out(
        "note: only SOLD shares are corrected. lots.avg_cost is untouched, so "
        "unrealised P&L for this position still means 'since the start of the year'."
    )


def correct_from_broker(
    session: Session,
    *,
    user_id: str,
    account_name: str,
    rows: Sequence[GainLossRow],
    broker: str,
    write: bool = False,
    out: Callable[[str], None] = print,
    refused: Sequence[str] = (),
) -> Plan:
    """Plan, report, apply, then commit or roll back.

    `broker` is required rather than defaulted. The database pairs
    `cost_basis_source = 'broker_gl'` with a named broker in both
    directions, so there is no correct value to fall back on -- and a
    default would silently attribute one broker's tax document to whichever
    name was typed first.
    """
    plan, fixes = plan_corrections(
        session, user_id=user_id, account_name=account_name, rows=rows
    )
    plan.refused_rows.extend(refused)
    _report(plan, write=write, out=out)

    for trade, cost in fixes:
        trade.cost_basis_per_share = cost
        trade.cost_basis_source = SOURCE
        trade.cost_basis_broker = broker
        # The broker's own term split is deliberately NOT written here.
        # None of the three exports gives a split this importer can trust
        # against THIS ledger's share count -- see the share-count section
        # of the report -- and NULL says "no split given" where 0 would
        # claim the broker reported nothing short-term.
        session.add(trade)

    if write:
        session.commit()
    else:
        session.rollback()
    return plan


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Correct sale cost bases from a broker Gain & Loss export "
                    "(dry run by default).",
    )
    parser.add_argument("--user-id", required=True, help="the sub claim of the JWT")
    parser.add_argument(
        "--account", required=True, help="the account the export belongs to"
    )
    parser.add_argument(
        "--gain-loss", required=True, help="path to the broker's realised export"
    )
    parser.add_argument(
        "--format",
        required=True,
        choices=sorted(READERS),
        help="which export format to read. Adding a broker adds a choice here "
             "and a module; the other readers do not change.",
    )
    parser.add_argument(
        "--broker",
        required=True,
        choices=sorted(READERS),
        help="whose figure this is, stored beside the source. Separate from "
             "--format because who produced a statement and what shape it "
             "came in are different questions -- a broker can change its "
             "export format without becoming a different broker.",
    )
    parser.add_argument(
        "--expected-rows",
        type=int,
        default=None,
        help="disposal rows counted when the run was planned; a mismatch means "
             "the export changed shape and aborts",
    )
    parser.add_argument(
        "--expected-total",
        type=float,
        default=None,
        help="total cost basis read off the statement; a mismatch means a "
             "WRONG COLUMN is being read, which the row count cannot see",
    )
    parser.add_argument(
        "--write",
        action="store_true",
        help="commit. Without this the whole write path runs and is rolled back.",
    )
    return parser


def _settings_database_url() -> str:
    from app.config import settings

    return settings.database_url


def main(argv: list[str] | None = None) -> int:
    # A Windows console is cp1252 by default and cannot encode the arrows or
    # the account names in the report; the UnicodeEncodeError is raised from
    # inside print, after the plan is built, so it reads as the correction
    # having crashed rather than the terminal being unable to hold it.
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            reconfigure(encoding="utf-8", errors="replace")

    args = build_parser().parse_args(argv)
    refused: list[str] = []
    try:
        reader = READERS[args.format]
        # A reader that can refuse rows individually says so by offering a
        # second entry point. Asking for it here rather than special-casing
        # a format keeps the broker's name out of this file's control flow.
        module = sys.modules[reader.__module__]
        with_refusals = getattr(module, "read_with_refusals", None)
        if with_refusals is not None:
            rows, refused = with_refusals(args.gain_loss)
        else:
            rows = reader(args.gain_loss)

        # Both assertions, and BEFORE anything is planned. They constrain
        # different failures: the count catches an export that changed
        # shape, the total catches a parser reading the wrong column.
        assert_expected_rows(rows, expected_rows=args.expected_rows)
        assert_expected_total(rows, expected_total=args.expected_total)
    except BrokerGLUnusable as exc:
        print(f"refusing to run: {exc}")
        return 1

    engine = create_engine(_settings_database_url())
    with Session(engine) as session:
        try:
            correct_from_broker(
                session,
                user_id=args.user_id,
                account_name=args.account,
                rows=rows,
                broker=args.broker,
                write=args.write,
                refused=refused,
            )
        except BrokerGLUnusable as exc:
            print(f"refusing to run: {exc}")
            return 1
    if not args.write:
        print("dry run: nothing was written. Re-run with --write to commit.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
