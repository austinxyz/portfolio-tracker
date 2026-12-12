"""Did the lots cleared this year have prices while they were still held?

The composition page now draws a lot on the days it actually held shares,
which is only visible if `prices` has rows for that ticker across those
days. The refresh only fetches tickers on OPEN lots, so a cleared position's
rows are never revisited -- they are whatever was written while it was open.
That is an argument, not a measurement, and nothing in the test suite can
settle it: a gap does not turn anything red, it just leaves a slice out of
the ring on those days.

Read-only. Prints row counts before anything else, because the cheapest way
to tell which database you are pointed at is to see how many rows it has --
this repository has twice run something against production believing it was
local, and twice the output looked identical either way.

    cd backend && uv run python ../scripts/check_closed_lot_price_coverage.py
"""

from __future__ import annotations

import argparse
import os
import sys
from collections import defaultdict
from datetime import date

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "backend"))

from dotenv import load_dotenv  # noqa: E402
from sqlmodel import Session, create_engine, select  # noqa: E402

from app.models import Lot, LotStatus, Price, Trade, TradeAction  # noqa: E402

WINDOW_START = date(2026, 1, 1)


def _database_url() -> str:
    """The environment wins over `.env`, and the runner is told which it was.

    A previous session left DATABASE_URL exported and read production while
    reporting a local row count. Naming the source is the difference between
    an ambiguous run and a legible one.
    """
    if os.environ.get("DATABASE_URL"):
        return os.environ["DATABASE_URL"]
    load_dotenv(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "backend", ".env"))
    url = os.environ.get("DATABASE_URL")
    if not url:
        raise SystemExit("DATABASE_URL is not set, and backend/.env does not carry one")
    return url


def _redact(url: str) -> str:
    return url.split("@")[-1] if "@" in url else url


def report(session: Session, *, out=sys.stdout) -> int:
    """Print the coverage table. Returns the number of lots with a gap."""
    lots = list(session.exec(select(Lot)).all())
    prices = list(session.exec(select(Price).where(Price.as_of_date >= WINDOW_START)).all())
    trades = list(session.exec(select(Trade)).all())

    print(f"lots: {len(lots)}   prices since {WINDOW_START}: {len(prices)}   "
          f"trades: {len(trades)}", file=out)
    print(file=out)

    by_ticker: dict[str, set[date]] = defaultdict(set)
    for row in prices:
        by_ticker[row.ticker].add(row.as_of_date)
    # The days the page can draw at all: any day some ticker was quoted.
    window = sorted({row.as_of_date for row in prices})

    sells: dict[object, list[Trade]] = defaultdict(list)
    for t in trades:
        if t.action is TradeAction.sell and t.trade_date >= WINDOW_START:
            sells[t.lot_id].append(t)

    gaps = 0
    checked = 0
    for lot in lots:
        if lot.status is not LotStatus.closed or not sells.get(lot.id):
            continue
        cleared_on = max(t.trade_date for t in sells[lot.id])
        held = [d for d in window if d < cleared_on]
        if not held:
            continue
        checked += 1
        have = len([d for d in held if d in by_ticker.get(lot.ticker, set())])
        flag = "" if have == len(held) else "   <-- GAP"
        if have != len(held):
            gaps += 1
        print(f"{lot.ticker:<8} cleared {cleared_on}  "
              f"{have}/{len(held)} days priced{flag}", file=out)

    print(file=out)
    if checked == 0:
        print("no lot was cleared inside the window -- nothing to check", file=out)
    else:
        print(f"{checked} cleared lots checked, {gaps} with a gap", file=out)
    return gaps


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.parse_args(argv)
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    url = _database_url()
    print(f"database: {_redact(url)}", file=sys.stdout)
    with Session(create_engine(url)) as session:
        report(session)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
