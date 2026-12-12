"""Tag the EBAY vests in `trades.kind`.

WRITES TO THE DATABASE, and only with --write. Dry run by default, and the
dry run walks the whole write path before rolling back rather than returning
early -- a dry run that adds nothing satisfies "the table did not change"
while exercising none of the write path and hiding every conflict that only
surfaces on the real run.

WHY. `trades.action` has only buy and sell, so an RSU vest and a cash
purchase are the same row shape. Four buys -- one ticker at one broker, all
on one date -- are vests, and any sum of buys called "money I put in" is too
high by their whole market value. Correcting it moved the year's net
contribution WITHOUT CHANGING ITS SIGN, so nothing on screen would have
revealed it.

The four rows already say `RSU vest 1/4` .. `4/4` in `note`. This does not
read that -- note is free text, and `ilike '%rsu%'` is a predicate that
drifts. The rows are selected by ticker, account and action, and the note is
printed so the operator can see the two agree.

THE REPORT PRINTS BEFORE THE COMMIT. A receipt printed afterwards cannot
stop a bad write. This repository shipped one: accounts and their tax_type
printed after `commit()`, and tax_type cannot be changed once written -- the
first real run showed a wrong classification with the row already in.

NO DATE FILTER. An employer's stock vests whatever year it landed in. If
this finds more than the four known rows, that is information: it says so
and does not tag the extras, because the assumption behind the script has
stopped holding.

ROW COUNT FIRST. Local and production differ there (141 against 134 on
2026-08-26), and a script's own output cannot say which database it reached
-- that is the thing being established. Judging where a write landed from
the script that did the writing is circular; check the other side too.

Run:  cd backend && uv run python ../scripts/backfill_trade_kind.py [--write]

TO UNDO:
    update trades set kind = null where kind = 'rsu_vest';
"""

from __future__ import annotations

import argparse
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Optional

_BACKEND = Path(__file__).resolve().parent.parent / "backend"
_SCRIPTS = Path(__file__).resolve().parent
for _p in (str(_BACKEND), str(_SCRIPTS)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

try:
    from sqlalchemy import func
    from sqlmodel import Session, create_engine, select

    from app.models import Account, Lot, Trade, TradeAction
except ImportError as exc:  # pragma: no cover - mirrors the sibling scripts
    raise SystemExit(
        f"{exc}\n\n"
        "This almost always means the working directory, not a missing "
        "package. scripts/ is not its own uv project -- it borrows "
        "backend/'s environment -- so it has to be run from there:\n\n"
        "    cd backend\n"
        "    uv run python ../scripts/backfill_trade_kind.py --help\n"
    ) from exc

#: The one value trades.kind may hold. Matched character for character by
#: the CHECK in 0014 and in models.py.
TAG = "rsu_vest"

TICKER = "EBAY"
#: The default, overridable with --account. Not a constant, because this
#: matches by exact string and the spelling is not stable across databases:
#: the local one holds an `ETRADE` account under one user and an `E*TRADE`
#: account under another. A miss looks exactly like "already done", so the
#: report names the accounts that do exist and this flag lets the operator
#: act on that without editing the file.
ACCOUNT = "ETRADE"

#: What the owner confirmed on 2026-08-26: four vest buys, and no
#: sell-to-cover among the five sales. A different count does not mean tag
#: more rows -- it means the assumption stopped holding.
EXPECTED = 4


@dataclass(frozen=True)
class Plan:
    found: int
    to_set: int
    already: int


def _vest_buys(session: Session, user_id: str, account: str) -> list[Trade]:
    """The candidate rows: this ticker, this account, acquisitions only.

    A sale is never a vest. The owner confirmed none of the five EBAY sales
    is a sell-to-cover, so there is no disposal here to reclassify.
    """
    return list(
        session.exec(
            select(Trade)
            .join(Lot, Lot.id == Trade.lot_id)
            .join(Account, Account.id == Lot.account_id)
            .where(
                Lot.user_id == user_id,
                Lot.ticker == TICKER,
                Account.name == account,
                Trade.action == TradeAction.buy,
            )
            .order_by(Trade.trade_date, Trade.created_at)
        ).all()
    )


def backfill_trade_kind(
    session: Session,
    *,
    user_id: str,
    account: str = ACCOUNT,
    write: bool = False,
    out: Callable[[str], None] = print,
    before_rollback: Optional[Callable[[], None]] = None,
) -> Plan:
    """Plan, report, apply, then commit or roll back."""
    # FIRST, ahead of every other figure. Which database this reached is
    # the thing being established, and the script's own output cannot say
    # -- so the cheapest evidence goes at the top. Reported through `out`
    # rather than printed from main(): from there the requirement has no
    # coverage at all, because --help exits before reaching it.
    total = session.exec(select(func.count()).select_from(Trade)).one()
    out(f"trades in this database: {total}")

    rows = _vest_buys(session, user_id, account)
    pending = [t for t in rows if not t.kind]
    already = [t for t in rows if t.kind == TAG]

    # Reported BEFORE anything is applied. See the module docstring.
    out(f"{TICKER} / {account} purchases: {len(rows)}")
    if len(rows) != EXPECTED:
        out(
            f"  !! expected {EXPECTED} rows and found {len(rows)}. "
            "The assumption behind this script has stopped holding -- "
            "look before writing."
        )
    if not rows:
        # "Found 0" is a symptom; the account names are the diagnosis. This
        # matches an account by exact string, and the local database holds
        # BOTH `ETRADE` and `E*TRADE` -- under different users, but in one
        # database. A spelling miss looks exactly like "already done", and
        # the operator's next question is always what it IS called.
        # SQLModel's exec() unwraps a single-column select to scalars, not
        # to 1-tuples -- destructuring `for (name,) in ...` raises here.
        existing = sorted(
            session.exec(
                select(Account.name).where(Account.user_id == user_id)
            ).all()
        )
        out(
            f"  no rows matched. Accounts for {user_id!r}: "
            + (", ".join(repr(n) for n in existing) or "(none)")
        )
    for trade in rows:
        after = trade.kind or TAG
        out(
            f"  {trade.trade_date}  {float(trade.shares):>10,.4f} @ "
            f"{float(trade.price):>8,.2f}  note={trade.note!r}  "
            f"kind {trade.kind!r} -> {after!r}"
        )
    out(f"{len(pending)} to set, {len(already)} already tagged")

    # Only fills a gap. A row that already says something is left alone --
    # re-running must not rewrite what an earlier run decided.
    for trade in pending:
        trade.kind = TAG

    plan = Plan(found=len(rows), to_set=len(pending), already=len(already))

    if write:
        session.commit()
        out(f"written: {plan.to_set} rows.")
        return plan

    if before_rollback is not None:
        before_rollback()
    session.rollback()
    out("dry run: nothing was written. Re-run with --write to commit.")
    return plan


def _database_url() -> str:
    import os

    url = os.environ.get("DATABASE_URL")
    if not url:
        from dotenv import load_dotenv

        load_dotenv(_BACKEND / ".env")
        url = os.environ.get("DATABASE_URL")
    if not url:
        raise SystemExit("DATABASE_URL is not set.")
    return url


def main(argv: Optional[list[str]] = None) -> int:
    # cp1252 cannot encode the arrows or a Chinese account name, and the
    # exception would be raised from inside print() -- after the plan is
    # computed, so it reads as the backfill exploding rather than as the
    # terminal being unable to hold the characters. The owner runs this on
    # Windows.
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write", action="store_true", help="commit (default: dry run)")
    parser.add_argument("--user", default="owner", help="user_id whose lots to scan")
    parser.add_argument(
        "--account",
        default=ACCOUNT,
        help=f"account name, matched exactly (default: {ACCOUNT!r})",
    )
    args = parser.parse_args(argv)

    engine = create_engine(_database_url())
    with Session(engine) as session:
        backfill_trade_kind(
            session, user_id=args.user, account=args.account, write=args.write
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
