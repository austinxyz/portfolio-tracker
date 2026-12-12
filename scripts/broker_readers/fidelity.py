"""Fidelity's closed-lots export: csv, 9 columns, one row per tax lot.

THE TERM COLUMNS ARE WRONG AND LOOK FINE. All 65 lots in the real file put
their figure in `Long-term gain/loss` and leave `Short-term gain/loss` as
` --`; 59 of them were held under a year, one for six days. It is not an
export defect — the account is a Roth, nothing in it is classified for tax,
and Fidelity's own screen agrees with the file. Copying the column would
misreport those 59, and would do it while producing an entirely ordinary
report.

So the columns are read only into `broker_term`, for `term_mismatches` to
complain about. Term itself comes from the dates, in the contract module,
like it does for the other two brokers.

WRITTEN ZEROES. Nine real rows carry a literal `$0.00` in `Cost basis` —
not a blank. `broker_gl.py`'s original guard tested for blanks, so these
would have passed through and reported their whole proceeds as gain. The
contract refuses them now; this reader catches the refusal PER ROW and
counts it, because discarding all 65 over 9 of them would keep 56 good rows
out for no reason.

`Symbol(CUSIP)` is one merged column: `EOSE(29415C101)`. That quirk stays
here. It is the concrete thing the spec means by one format's oddity not
leaking into another's code path.
"""

from __future__ import annotations

from datetime import date, datetime
from pathlib import Path

from broker_readers import (
    READERS,
    GainLossRow,
    read_csv_rows,
    term_from_realised,
)

# Verbatim from the export. All nine are listed; this file is small enough
# that everything in it is either read or deliberately not read.
COL_SYMBOL = "Symbol(CUSIP)"
COL_ACQUIRED = "Date acquired"
COL_SOLD = "Date sold"
COL_QUANTITY = "Quantity"
COL_COST = "Cost basis"
COL_PROCEEDS = "Proceeds"
COL_SHORT_TERM = "Short-term gain/loss"
COL_LONG_TERM = "Long-term gain/loss"

_REQUIRED = (
    COL_SYMBOL, COL_ACQUIRED, COL_SOLD, COL_QUANTITY, COL_COST,
    COL_PROCEEDS, COL_SHORT_TERM, COL_LONG_TERM,
)


def _ticker(raw: str) -> str:
    """`EOSE(29415C101)` -> `EOSE`. The CUSIP is not stored anywhere."""
    return str(raw).split("(", 1)[0].strip().upper()


def _parse_date(raw: str) -> date:
    """This export writes ISO dates. Chase's writes MM/DD/YYYY."""
    return datetime.strptime(str(raw).strip(), "%Y-%m-%d").date()


def _cost_per_share(row: dict) -> float:
    """`Cost basis` is the whole lot, so the per-share figure is derived.

    Chase publishes `Unit Cost Basis` directly; this file does not, and
    passing the lot total through as a per-share cost would overstate basis
    by the share count — for the 100-share EOSE lot, a hundredfold.
    """
    return _money(row[COL_COST]) / float(str(row[COL_QUANTITY]).replace(",", ""))


def _money(raw) -> float:
    text = str(raw or "").replace(",", "").replace("$", "").strip()
    return float(text)


def read_with_refusals(path: str | Path) -> tuple[list[GainLossRow], list[str]]:
    """The rows, and one line per row that could not be made into one.

    Two return values rather than one, because the caller has to be able to
    print the refusals. A reader that returned only the good rows would make
    "nine lots had no basis" and "the account only had fifty-six lots" the
    same output.
    """
    rows: list[GainLossRow] = []
    refused: list[str] = []
    for raw in read_csv_rows(path, required=_REQUIRED):
        ticker = _ticker(raw.get(COL_SYMBOL, ""))
        try:
            rows.append(
                GainLossRow.build(
                    ticker=ticker,
                    quantity=raw[COL_QUANTITY],
                    acquired_date=_parse_date(raw[COL_ACQUIRED]),
                    sell_date=_parse_date(raw[COL_SOLD]),
                    cost_per_share=_cost_per_share(raw),
                    broker_term=term_from_realised(
                        raw.get(COL_SHORT_TERM), raw.get(COL_LONG_TERM)
                    ),
                    proceeds=raw.get(COL_PROCEEDS),
                )
            )
        except (ValueError, ZeroDivisionError) as exc:
            refused.append(
                f"{ticker} acquired {raw.get(COL_ACQUIRED)} sold "
                f"{raw.get(COL_SOLD)}: {exc}"
            )
    return rows, refused


def read(path: str | Path) -> list[GainLossRow]:
    """The registry entry point. Refusals are dropped, never reinstated."""
    rows, _ = read_with_refusals(path)
    return rows


READERS["fidelity"] = read
