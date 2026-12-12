"""Reading cost bases out of positions.md, a file this repo does not own.

The figures here are the BROKER'S, and the broker accounts FIFO while this
app averages. Anything taken from this file therefore gets written with
source 'imported' -- the marker exists precisely because a FIFO figure and
an average-cost figure are the same shape and the same magnitude, and after
they are both in the column nothing distinguishes them.

Every failure in this module is fatal by design. See D5: a partial result
and a complete one read identically in the output, and nobody counts the
lines. So the choice is deliberately not "fill in what we can" -- it is
"produce every promised figure, or produce none and say why".
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Iterable

from markdown_tables import _find_table, _parse_date, _parse_money, _parse_tables


class ClosedPositionsUnusable(Exception):
    """The external file cannot be used, so nothing at all will be written.

    Not a warning. Every raise site here has a "carry on with fewer rows"
    alternative that would look like success in the output.
    """


@dataclass(frozen=True)
class ClosedPosition:
    """One row of the Closed Positions table, as written by the owner."""

    ticker: str
    account: str
    shares: float
    avg_cost: float
    sell_date: date
    pnl: float | None


# Held to the columns actually used. Requiring the whole header set would
# make this break on a column being added, which happens to that file often
# and has nothing to do with the figures being read.
# "AvgCost", not "Avg Cost": the shared parser rewrites that header via
# _HEADER_ALIASES. Spelling it as it appears in the file finds no table at
# all, and the error says "no closed-positions table found" -- which reads
# like the file is wrong rather than this line.
# "Closed Date", not "Sell Date", and "AvgCost" because the shared parser
# rewrites "Avg Cost" via _HEADER_ALIASES. Both were got wrong first time
# round: the test fragment invented its own header names instead of copying
# the real table's, so the parser was pinned to a column that does not
# exist. Every test was green and the first real run found no table at all.
#
# Only the Closed Positions table carries "Closed Date" -- the Active and
# ETF tables in the same file do not -- so requiring it here is also what
# selects the right table.
_REQUIRED = {"Ticker", "Account", "Shares", "AvgCost", "Closed Date"}


def parse_closed_positions(
    md_text: str, *, expected_rows: int | None = None
) -> list[ClosedPosition]:
    """Rows of the Closed Positions table, in file order.

    `expected_rows` is the caller stating what it counted when it planned
    the run. A mismatch means the file moved underneath the plan, and the
    figures about to be written are no longer the ones that were reconciled.
    """
    tables = _parse_tables(md_text)
    rows = _find_table(tables, _REQUIRED)
    if not rows:
        raise ClosedPositionsUnusable(
            "no closed-positions table found: expected a pipe table with columns "
            f"{sorted(_REQUIRED)}"
        )

    for r in rows:
        # _parse_money turns a blank cell into 0.0, and a cost basis of 0.0
        # is not obviously wrong anywhere downstream: it multiplies, it
        # subtracts, and it yields a realized gain equal to the full
        # proceeds. Twelve lots in this database already hold avg_cost = 0
        # from a path that did exactly this.
        if not r["AvgCost"].strip():
            raise ClosedPositionsUnusable(
                f"{r['Ticker'].strip()} {r['Closed Date'].strip()} has a blank Avg Cost; "
                "a blank reads as 0.00, which is a usable-looking cost basis that "
                "reports the entire proceeds as gain"
            )

    out: list[ClosedPosition] = []
    for r in rows:
        try:
            out.append(
                ClosedPosition(
                    ticker=r["Ticker"].strip().upper(),
                    account=r["Account"].strip(),
                    shares=_parse_money(r["Shares"]),
                    avg_cost=_parse_money(r["AvgCost"]),
                    sell_date=_parse_date(r["Closed Date"]),
                    pnl=_parse_money(r["P&L $"]) if r.get("P&L $", "").strip() else None,
                )
            )
        except (ValueError, KeyError) as exc:
            # A bare ValueError from deep in the parser tells the operator
            # that some string is not a float, and nothing about which row of
            # which file. This is a hand-maintained file; naming the row is
            # the whole difference between a two-minute fix and a hunt.
            raise ClosedPositionsUnusable(
                f"{r.get('Ticker', '?').strip()} "
                f"{r.get('Closed Date', '?').strip()}: cannot read this row -- {exc}"
            ) from exc

    if expected_rows is not None and len(out) != expected_rows:
        raise ClosedPositionsUnusable(
            f"expected {expected_rows} closed-position rows but parsed {len(out)} rows; "
            "the file changed since the run was planned, so the reconciliation it was "
            "based on no longer holds"
        )
    return out


def read_closed_positions(
    path: str | Path, *, expected_rows: int | None = None
) -> list[ClosedPosition]:
    """parse_closed_positions, from a file.

    A missing file is fatal rather than "no rows". Returning an empty list
    would send the caller down the successful path having filled in nothing,
    and the count it prints would be the only evidence -- see D5.
    """
    p = Path(path)
    if not p.is_file():
        raise ClosedPositionsUnusable(
            f"positions.md not found at {p}; this path cannot fill in any cost basis "
            "without it, and will not write a partial result"
        )
    return parse_closed_positions(p.read_text(encoding="utf-8"), expected_rows=expected_rows)


def index_closed_positions(
    rows: Iterable[ClosedPosition],
) -> dict[tuple[str, str], ClosedPosition]:
    """The (ticker, sell date) lookup, with duplicates refused.

    Every consumer must go through this. A second, inline matcher elsewhere
    is not a duplicate implementation for long -- it is one that silently
    keeps whichever row came first while this one raises, and the sale ends
    up carrying the other row's cost basis with nothing to show for it.
    """
    by_key: dict[tuple[str, str], ClosedPosition] = {}
    for r in rows:
        key = (r.ticker.upper(), r.sell_date.isoformat())
        if key in by_key:
            raise ClosedPositionsUnusable(
                f"{key[0]} {key[1]} appears more than once in the closed-positions "
                "table; the key used for matching cannot tell them apart, and "
                "silently keeping one would give a sale the other row's cost basis"
            )
        by_key[key] = r
    return by_key

# match_closed_positions used to live here: it took the sales, matched them,
# and refused on a shortfall. It was deleted rather than kept, because
# nothing called it -- the backfill does its matching inside plan_backfill,
# where it also has the lot and the ledger -- and a second matcher that
# nothing exercises is a divergence waiting to happen. It had already
# diverged once: it refused duplicate keys while the live path took the
# first of them silently, which is what index_closed_positions above now
# stops for both.
#
# The shortfall gate it carried is not gone: it is
# backfill_cost_basis.plan_backfill's `expected_imports`, applied where the
# matching actually happens and where the unmatched rows can be named.
