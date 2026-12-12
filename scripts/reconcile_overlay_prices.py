"""Compare stored closes against rwh-overlay's daily portfolio snapshots.

INVOCATION (a test runs exactly this):

    cd backend && uv run python ../scripts/reconcile_overlay_prices.py \\
        --overlay-dir ~/projects/personal/rwh-overlay/data/portfolio

Add --start / --end to narrow the comparison. Read-only: this script never
writes to the database.

WHY THIS EXISTS. The overlay's portfolio run recorded a price per lot on
every day it ran -- eight consecutive trading days as of 2026-08-14. That is
an independent record of the same closes, so it is a control group nobody
had to build, and the range backfill is exactly the kind of change that
looks right in tests and is wrong about a whole month of dates.

DISAGREEMENT IS NOT FAILURE. The overlay read
`yf.download(period="5d")["Close"].iloc[-1]` and filed it under the day the
script ran -- the last bar in a window, not a named day. Run after the close
that IS the close; run mid-session it is that moment's price. So a day that
differs tells you when the overlay ran, not that this import is wrong.
Exiting non-zero on that would teach whoever runs this to ignore it.

Unreadable inputs ARE a failure: a report built from nothing looks exactly
like a report showing agreement.
"""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

# Running this file directly puts scripts/ on sys.path and nothing else; the
# working directory is NOT added. Same guard as the other scripts here.
_SCRIPTS = Path(__file__).resolve().parent
_BACKEND = _SCRIPTS.parent / "backend"
for _path in (str(_SCRIPTS), str(_BACKEND)):
    if _path not in sys.path:
        sys.path.insert(0, _path)

# Both sides carry two decimals, so anything below half a cent is float
# noise. Reporting it would bury the differences that mean something.
TOLERANCE = 0.005

Key = tuple[str, str]  # (ticker, ISO date)


@dataclass(frozen=True)
class Difference:
    key: Key
    overlay: float
    stored: float

    @property
    def delta(self) -> float:
        return self.stored - self.overlay


@dataclass
class Report:
    agreed: list[Key] = field(default_factory=list)
    differed: list[Difference] = field(default_factory=list)
    overlay_only: list[Key] = field(default_factory=list)
    stored_only: list[Key] = field(default_factory=list)


def load_overlay_prices(directory: str | Path) -> dict[Key, float]:
    """Every (ticker, day) price in the overlay's snapshot files.

    A lot with no price is SKIPPED, not read as zero: the overlay writes null
    when it could not price something, and calling that 0.0 would report a
    total disagreement against a perfectly good close.
    """
    # PowerShell does not expand `~` when handing an argument to a native
    # executable, and Path does not either, so the tilde would arrive intact
    # and the failure would name a directory that is plainly there.
    root = Path(directory).expanduser()
    if not root.is_dir():
        raise FileNotFoundError(
            f"overlay snapshot directory not found at {root}; without it this "
            "comparison has nothing to compare and would print an empty report "
            "that looks like agreement"
        )

    out: dict[Key, float] = {}
    for path in sorted(root.glob("*.json")):
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            continue
        if not isinstance(payload, dict):
            continue  # one file is a bare list from a different tool
        day = str(payload.get("generated") or path.stem)
        for lot in payload.get("lots") or []:
            price = lot.get("price")
            ticker = lot.get("ticker")
            if price is None or not ticker:
                continue
            out[(str(ticker), day)] = float(price)
    return out


def compare(overlay: dict[Key, float], stored: dict[Key, float]) -> Report:
    """Split the two sides into agreed, differed, and present-on-one-side.

    The last pair is neither agreement nor disagreement: there is nothing to
    compare. The overlay only priced tickers still held, so its absences are
    expected and must not read as mismatches.
    """
    report = Report()
    for key in sorted(overlay.keys() & stored.keys()):
        a, b = overlay[key], stored[key]
        if abs(a - b) <= TOLERANCE:
            report.agreed.append(key)
        else:
            report.differed.append(Difference(key=key, overlay=a, stored=b))
    report.overlay_only = sorted(overlay.keys() - stored.keys())
    report.stored_only = sorted(stored.keys() - overlay.keys())
    return report


def load_stored_prices(start: date | None, end: date | None) -> dict[Key, float]:
    """What this database holds, as the same (ticker, day) mapping."""
    from sqlmodel import Session, create_engine, select

    from app.config import settings
    from app.models import Price

    engine = create_engine(settings.database_url)
    with Session(engine) as session:
        rows = session.exec(select(Price)).all()
    return {
        (r.ticker, r.as_of_date.isoformat()): float(r.price)
        for r in rows
        if (start is None or r.as_of_date >= start)
        and (end is None or r.as_of_date <= end)
    }


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Compare stored closes against rwh-overlay's daily "
                    "portfolio snapshots (read-only).",
    )
    parser.add_argument(
        "--overlay-dir", required=True,
        help="rwh-overlay/data/portfolio -- the directory of *.json snapshots",
    )
    parser.add_argument("--start", default=None, help="ISO date, inclusive")
    parser.add_argument("--end", default=None, help="ISO date, inclusive")
    return parser


def _render(report: Report, out) -> None:
    out(f"=== agreed ({len(report.agreed)}) ===")
    for ticker, day in report.agreed:
        out(f"  {ticker} {day}")
    out(f"=== differed ({len(report.differed)}) ===")
    for row in report.differed:
        out(
            f"  {row.key[0]} {row.key[1]}  overlay {row.overlay:.4f}  "
            f"stored {row.stored:.4f}  delta {row.delta:+.4f}"
        )
    out(
        "note: a difference is evidence about WHEN the overlay ran, not that "
        "this import is wrong. It read the last bar of a 5-day window and "
        "filed it under the run date, so a mid-session run records that "
        "moment's price."
    )
    out(f"=== in the overlay only ({len(report.overlay_only)}) ===")
    for ticker, day in report.overlay_only:
        out(f"  {ticker} {day}")
    out(f"=== in this database only ({len(report.stored_only)}) ===")
    for ticker, day in report.stored_only:
        out(f"  {ticker} {day}")


def main(argv: list[str] | None = None) -> int:
    # A Windows console is cp1252 by default and cannot encode the arrows or
    # the account names; the UnicodeEncodeError is raised from inside print,
    # after the work is done, so it reads as the comparison having crashed
    # rather than the terminal being unable to hold it.
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            reconfigure(encoding="utf-8", errors="replace")

    args = build_parser().parse_args(argv)
    try:
        overlay = load_overlay_prices(args.overlay_dir)
    except FileNotFoundError as exc:
        print(f"refusing to run: {exc}")
        return 1

    start = date.fromisoformat(args.start) if args.start else None
    end = date.fromisoformat(args.end) if args.end else None
    stored = load_stored_prices(start, end)

    _render(compare(overlay, stored), print)
    # Zero even when everything differed. See the module docstring.
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
