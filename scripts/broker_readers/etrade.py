"""E*TRADE's "G&L Expanded" export: xlsx, 47 columns, one row per tax lot.

A Summary row sits at the top carrying totals and nothing identifying.

WHICH COLUMN. `Adjusted Cost Basis Per Share`, always. The unadjusted
`Acquisition Cost Per Share` is wrong for both plan types this file
contains, and wrong in the same direction:

    RS (restricted stock)  Acquisition is 0 -- the shares cost nothing to
                           receive. Basis is the vest-date fair market
                           value, recognised as ordinary income, and that
                           is what Adjusted holds. Reading Acquisition
                           makes the entire proceeds look like gain.

    ESPP                   Acquisition is the discounted purchase price.
                           The discount is recognised as ordinary income
                           and belongs in basis; Adjusted has already added
                           it back. Reading Acquisition understates basis
                           by the discount.

Both mistakes overstate gain, and both produce a perfectly ordinary
positive number. The RSU one would now be caught anyway -- the contract
refuses a zero cost -- but the ESPP one would not, which is why the two
have separate tests.

NO TERM COLUMN IS READ. This export has `Capital Gains Status`, and it is
ignored: term comes from the dates, once, in the contract module. Reading a
broker's own classification is what would have misreported fifty-nine of
Fidelity's disposals.
"""

from __future__ import annotations

from datetime import date, datetime
from pathlib import Path
from typing import Iterable

from broker_readers import READERS, BrokerGLUnusable, GainLossRow, expand

# Verbatim from the export. Only what is read is listed.
COL_RECORD_TYPE = "Record Type"
COL_SYMBOL = "Symbol"
COL_PLAN_TYPE = "Plan Type"
COL_QUANTITY = "Quantity"
COL_DATE_ACQUIRED = "Date Acquired"
COL_DATE_SOLD = "Date Sold"
COL_ADJUSTED_PER_SHARE = "Adjusted Cost Basis Per Share"
COL_TOTAL_PROCEEDS = "Total Proceeds"

_REQUIRED = (
    COL_RECORD_TYPE, COL_SYMBOL, COL_PLAN_TYPE, COL_QUANTITY,
    COL_DATE_ACQUIRED, COL_DATE_SOLD, COL_ADJUSTED_PER_SHARE,
    COL_TOTAL_PROCEEDS,
)


def _parse_date(raw) -> date:
    """The export writes MM/DD/YYYY; openpyxl may hand back a datetime."""
    if isinstance(raw, datetime):
        return raw.date()
    if isinstance(raw, date):
        return raw
    return datetime.strptime(str(raw).strip(), "%m/%d/%Y").date()


def read_gain_loss(path: str | Path) -> list[dict]:
    """Every row of the first sheet, as dicts keyed by the header row.

    A missing file is fatal rather than "no rows". Returning an empty list
    would send the caller down the successful path having corrected nothing,
    and the count it prints would be the only evidence.
    """
    import openpyxl

    # See broker_readers.expand: PowerShell passes `~` through literally.
    p = expand(path)
    if not p.is_file():
        raise BrokerGLUnusable(
            f"gain & loss export not found at {p}; this path cannot correct any "
            "cost basis without it, and will not write a partial result"
        )

    wb = openpyxl.load_workbook(p, data_only=True)
    rows = list(wb.active.iter_rows(values_only=True))
    if not rows:
        raise BrokerGLUnusable(f"{p} has no rows at all")

    headers = [str(h).strip() if h is not None else "" for h in rows[0]]
    missing = [c for c in _REQUIRED if c not in headers]
    if missing:
        raise BrokerGLUnusable(
            f"{p} is missing expected columns {missing}. Found: {headers[:12]}..."
        )
    return [dict(zip(headers, r)) for r in rows[1:]]


def parse_gain_loss(
    raw: Iterable[dict], *, expected_rows: int | None = None
) -> list[GainLossRow]:
    """The disposed lots, skipping the Summary row.

    `expected_rows` is the caller stating what it counted when it planned
    the run; a mismatch means the export moved underneath that plan.
    """
    out: list[GainLossRow] = []
    for r in raw:
        if str(r.get(COL_RECORD_TYPE, "")).strip().lower() != "sell":
            continue  # the Summary row, and anything else non-disposal

        # `or ""` before str(), not after: openpyxl hands back None for an
        # empty cell, and `str(None)` is the four-character string "None" --
        # perfectly truthy, and it would sail past the contract's empty-ticker
        # guard and into the results as a ticker nothing can ever match.
        ticker = str(r.get(COL_SYMBOL) or "").strip()
        try:
            out.append(
                GainLossRow.build(
                    ticker=ticker,
                    quantity=r[COL_QUANTITY],
                    acquired_date=_parse_date(r[COL_DATE_ACQUIRED]),
                    sell_date=_parse_date(r[COL_DATE_SOLD]),
                    cost_per_share=r.get(COL_ADJUSTED_PER_SHARE),
                    plan_type=str(r.get(COL_PLAN_TYPE, "")),
                    proceeds=r.get(COL_TOTAL_PROCEEDS),
                )
            )
        except ValueError as exc:
            # A refusal here is fatal for this export rather than counted.
            # E*TRADE's file is small, every row is equity compensation with
            # a known basis, and a blank in it means the export is wrong --
            # unlike Fidelity's, where nine zero-cost lots out of sixty-five
            # are an ordinary feature of the account.
            raise BrokerGLUnusable(
                f"{ticker} sold {r.get(COL_DATE_SOLD)}: {exc}"
            ) from exc

    if expected_rows is not None and len(out) != expected_rows:
        raise BrokerGLUnusable(
            f"expected {expected_rows} disposal rows but parsed {len(out)} rows; "
            "the export changed since the run was planned, so the reconciliation "
            "it was based on no longer holds"
        )
    return out


def read(path: str | Path) -> list[GainLossRow]:
    """The registry entry point: path in, contract rows out."""
    return parse_gain_loss(read_gain_loss(path))


READERS["etrade"] = read
