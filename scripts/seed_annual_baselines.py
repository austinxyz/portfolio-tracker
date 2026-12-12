"""Record what each lot held, and at what price, on the first day of the year.

INVOCATION (a test runs exactly this, because the previous script in this
repo shipped with a documented command that did not work at all):

    cd backend && uv run python ../scripts/seed_annual_baselines.py --user-id <sub>

Add --write to commit. DRY-RUN IS THE DEFAULT, and it walks the whole write
path before rolling back rather than returning early — otherwise the first
constraint violation surfaces during the real run, when there is no dry-run
left to catch it.

WHERE THE NUMBERS COME FROM. `lots.opening_shares` and
`lots.opening_cost_per_share`, written by migrate_from_markdown from the
rows noted `Jan1开盘余额`. That Price is a MARKET mark taken off a year-end
statement, not an acquisition cost — checked against the 2025 closes, every
one within 0.5%. Copying it into its own table is the point of this script:
`acquisition-cost-import` will overwrite opening_cost_per_share, and the
annual figures must not move when it does.

WHAT STOPS THE RUN. A lot whose ledger sells shares it never bought must
have held them before the ledger starts, and if nothing recorded how many,
this refuses. Treating it as zero does not fail — it produces a number, and
that number counts the position's entire year of appreciation as gain.

WHAT DOES NOT STOP THE RUN. The share count derived from the ledger
(current − buys + sells) disagreeing with the recorded one. Three lots in
the real data disagree for known reasons: test data, a monthly-statement
share reconciliation whose ledger is itself approximate, and DRIP rounding.
Both figures are printed; the recorded one is written.

TO UNDO:

    delete from annual_baselines where as_of_date = '2026-01-01';
"""

from __future__ import annotations

import argparse
import sys
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Callable

# Before importing app.*, and the placement is the whole point: running this
# file directly puts scripts/ on sys.path and nothing else — the working
# directory is NOT added — so `import app.models` fails even when invoked
# from backend/ exactly as documented above.
_BACKEND = Path(__file__).resolve().parent.parent / "backend"
if str(_BACKEND) not in sys.path:
    sys.path.insert(0, str(_BACKEND))

from sqlmodel import Session, create_engine, select

from app.models import Account, AnnualBaseline, Lot, Trade, TradeAction
from app.market_data import fetch_closes_on
from app.services.annual import shares_held_at

_EPS = 1e-9
SOURCE = "jan1_statement"
# For lots nobody recorded a mark for. Kept distinct on purpose: the
# statement figures and a price feed are both defensible and they are not
# the same thing.
SOURCE_DERIVED = "derived_close"


class BaselineUnusable(Exception):
    """A lot held shares at the start of the year and nothing recorded it.

    Raised rather than defaulted to zero. Zero produces a perfectly ordinary
    number in which that position's entire year of appreciation is counted
    as gain, and nothing downstream can tell.
    """


@dataclass
class Plan:
    to_write: list[str] = field(default_factory=list)
    # Written from a fetched close rather than a recorded statement figure.
    filled_from_close: list[str] = field(default_factory=list)
    already_present: list[str] = field(default_factory=list)
    not_held_at_start: list[str] = field(default_factory=list)
    # Recorded vs derived disagree. Reported, never blocking.
    share_count_notes: list[str] = field(default_factory=list)


def _label(lot: Lot, account_name: str) -> str:
    return f"{lot.ticker} | {account_name}"


def _closes_for(tickers: list[str], as_of: date) -> dict[str, float]:
    """The feed, wrapped so a failure names the lots it was for.

    A raise from here reaches the caller as a refusal rather than a
    traceback, and an empty answer for one ticker is not zero -- the caller
    refuses that lot by name.
    """
    try:
        return fetch_closes_on(tickers, as_of)
    except Exception as exc:  # noqa: BLE001 -- any feed failure is the same answer
        raise BaselineUnusable(
            f"could not fetch closing prices for {sorted(set(tickers))} on "
            f"{as_of.isoformat()}: {exc}. Nothing was written."
        ) from exc


def plan_baselines(
    session: Session,
    *,
    user_id: str,
    as_of: date,
    fill_from_close: bool = False,
) -> tuple[Plan, list[AnnualBaseline]]:
    """Work out every row without touching anything.

    `fill_from_close` is opt-in and stays that way. A script that quietly
    reaches for an external price to cover a gap produces output identical
    to one that had no gap, and the refusal is the entire point of the gate.
    """
    plan = Plan()
    rows: list[AnnualBaseline] = []

    accounts = {
        a.id: a.name
        for a in session.exec(select(Account).where(Account.user_id == user_id)).all()
    }
    lots = session.exec(select(Lot).where(Lot.user_id == user_id)).all()
    existing = {
        b.lot_id
        for b in session.exec(
            select(AnnualBaseline).where(AnnualBaseline.as_of_date == as_of)
        ).all()
    }

    ordered = sorted(lots, key=lambda x: (x.ticker, str(x.account_id)))

    # One batched fetch, and only for the lots that actually need it: a lot
    # with its own statement figure keeps it. The feed is the fallback, not
    # an upgrade.
    closes: dict[str, float] = {}
    if fill_from_close:
        needs = [
            lot.ticker
            for lot in ordered
            if lot.id not in existing
            and float(lot.opening_shares or 0.0) <= _EPS
            and shares_held_at(
                as_of,
                current_shares=lot.current_shares,
                trades=list(session.exec(select(Trade).where(Trade.lot_id == lot.id)).all()),
            ) > 1e-4
        ]
        if needs:
            closes = _closes_for(needs, as_of)

    for lot in ordered:
        name = accounts.get(lot.account_id, "?")
        trades = session.exec(select(Trade).where(Trade.lot_id == lot.id)).all()
        recorded = float(lot.opening_shares or 0.0)
        # Shared with the aggregation rather than computed here. The two had
        # different definitions of "held at the start of the year" and
        # disagreed on a real lot: the seeding refused ARKG | Chase while the
        # aggregation would have measured its whole year from zero.
        derived = shares_held_at(
            as_of, current_shares=lot.current_shares, trades=list(trades)
        )

        if recorded <= _EPS:
            # Nothing recorded. Either it genuinely started at zero, or the
            # record is missing — and the ledger is what tells them apart.
            if derived > 1e-4 and fill_from_close:
                # Before the price check, not after. The fetch list above
                # already skips lots that have a baseline, so demanding a
                # close for one of them asks for a price nobody went and
                # got -- and the run dies on a lot it had nothing to do.
                # ARKG | Chase (no close available) blocked seeding seven
                # unrelated new lots this way.
                if lot.id in existing:
                    plan.already_present.append(_label(lot, name))
                    continue
                close = closes.get(lot.ticker)
                if close is None or not (close > 0):
                    # Not zero. A zero mark reports the position's entire
                    # value as this year's gain, and the database CHECK
                    # would only catch it at flush time with a message about
                    # a constraint rather than about a ticker.
                    raise BaselineUnusable(
                        f"{_label(lot, name)} — no usable closing price for "
                        f"{lot.ticker} on {as_of.isoformat()}; it holds {derived:.4f} "
                        "shares that this year's trades do not account for and there "
                        "is nothing to mark them at. Nothing was written."
                    )
                rows.append(
                    AnnualBaseline(
                        user_id=user_id,
                        lot_id=lot.id,
                        as_of_date=as_of,
                        shares=derived,
                        price_per_share=float(close),
                        source=SOURCE_DERIVED,
                    )
                )
                plan.filled_from_close.append(
                    f"{_label(lot, name)} — {derived:.4f} @ {float(close):.4f} "
                    f"({SOURCE_DERIVED})"
                )
                continue
            if derived > 1e-4:
                raise BaselineUnusable(
                    f"{_label(lot, name)} — it holds {derived:.4f} more shares than "
                    f"this year's trades account for, so it held them on "
                    f"{as_of.isoformat()}, and no opening_shares is recorded. "
                    "Treating that as zero would count this position's entire year "
                    "of appreciation as gain. Nothing was written."
                )
            plan.not_held_at_start.append(_label(lot, name))
            continue

        price = lot.opening_cost_per_share
        if price is None or price <= 0:
            raise BaselineUnusable(
                f"{_label(lot, name)} — holds {recorded:.4f} shares at the start of "
                "the year with no opening price recorded, so there is no mark to "
                "measure the year against. Nothing was written."
            )

        if abs(derived - recorded) > 1e-4:
            plan.share_count_notes.append(
                f"{_label(lot, name)} — recorded {recorded} shares, ledger derives "
                f"{derived}. Writing the recorded figure."
            )

        if lot.id in existing:
            plan.already_present.append(_label(lot, name))
            continue

        rows.append(
            AnnualBaseline(
                user_id=user_id,
                lot_id=lot.id,
                as_of_date=as_of,
                shares=recorded,
                price_per_share=float(price),
                source=SOURCE,
            )
        )
        plan.to_write.append(
            f"{_label(lot, name)} — {recorded} @ {float(price):.4f} ({SOURCE})"
        )

    return plan, rows


def _report(plan: Plan, *, write: bool, out: Callable[[str], None]) -> None:
    out("=== will be written ===" if write else "=== would be written (dry run) ===")
    for line in plan.to_write or ["(none)"]:
        out(f"  {line}")
    out("=== filled from the closing price (no statement figure recorded) ===")
    for line in plan.filled_from_close or ["(none)"]:
        out(f"  {line}")
    out("=== already present, left alone ===")
    for line in plan.already_present or ["(none)"]:
        out(f"  {line}")
    out("=== not held at the start of the year, no baseline needed ===")
    for line in plan.not_held_at_start or ["(none)"]:
        out(f"  {line}")
    out("=== share counts worth a look (reported, not blocking) ===")
    for line in plan.share_count_notes or ["(none)"]:
        out(f"  {line}")
    out(
        f"{len(plan.to_write)} from statements, {len(plan.filled_from_close)} from "
        f"closes, {len(plan.already_present)} already present, "
        f"{len(plan.not_held_at_start)} not held, {len(plan.share_count_notes)} notes"
    )


def seed_baselines(
    session: Session,
    *,
    user_id: str,
    as_of: date,
    write: bool = False,
    fill_from_close: bool = False,
    out: Callable[[str], None] = print,
) -> Plan:
    """Plan, report, stage, then commit or roll back.

    The report is emitted BEFORE anything is staged and well before commit.
    production-data-import printed after committing; the first real run
    showed a wrong value and the row was already in, with no delete endpoint
    to take it back out.
    """
    plan, rows = plan_baselines(
        session, user_id=user_id, as_of=as_of, fill_from_close=fill_from_close
    )
    _report(plan, write=write, out=out)

    for row in rows:
        session.add(row)

    if write:
        session.commit()
    else:
        # Deliberately after staging: rolling back an empty session would
        # defer every constraint failure to the real run.
        session.rollback()
    return plan


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Seed the year-start baseline per lot (dry run by default).",
    )
    parser.add_argument("--user-id", required=True, help="the sub claim of the JWT")
    parser.add_argument(
        "--as-of",
        default="2026-01-01",
        help="the baseline date (ISO). One year per run; see annual-rollover.",
    )
    parser.add_argument(
        "--fill-from-close",
        action="store_true",
        help="for lots with no recorded year-start figure, fetch the closing "
             "price and mark them source=derived_close. Off by default: a "
             "silent fetch would make a gap look like complete data.",
    )
    parser.add_argument(
        "--write",
        action="store_true",
        help="commit. Without this the whole write path runs and is rolled back.",
    )
    return parser


def _settings_database_url() -> str:
    """Read DATABASE_URL lazily so --help works without one."""
    from app.config import settings

    return settings.database_url


def main(argv: list[str] | None = None) -> int:
    # The report carries em dashes and account names a Windows console
    # (cp1252 by default) cannot encode, and the failure is a
    # UnicodeEncodeError raised from inside print — after the plan is built,
    # so it reads as the seeding having crashed rather than the terminal
    # being unable to hold the characters.
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            reconfigure(encoding="utf-8", errors="replace")

    args = build_parser().parse_args(argv)
    engine = create_engine(_settings_database_url())
    with Session(engine) as session:
        try:
            seed_baselines(
                session,
                user_id=args.user_id,
                as_of=date.fromisoformat(args.as_of),
                write=args.write,
                fill_from_close=args.fill_from_close,
            )
        except BaselineUnusable as exc:
            # An expected refusal, not a crash. A traceback would bury the
            # one line naming the lot that needs attention.
            print(f"refusing to seed: {exc}")
            return 1
    if not args.write:
        print("dry run: nothing was written. Re-run with --write to commit.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
