"""Chase's "Realized Gain or Loss" export: csv, 36 columns, one row per lot.

WHICH COLUMN. `Cost Basis USD` divided by `Quantity`.

NOT `Unit Cost Basis`, which is a DISPLAY column: the same division already
done and rounded to two decimals. It is the obvious choice -- it is already
per share, which is what the contract stores -- and it is wrong in a way
that survives every plausible test.

Caught by parsing the real file and comparing against figures computed from
the dollar column: three of the four sales disagreed in the fourth decimal.
MCHI is out by 0.0019 per share, about eighteen cents across the lot. The
reader had a sample where the two columns agreed exactly, because the
sample derived one from the other -- the fixture and the bug shared an
assumption, which is the same shape as the invented header that got the
last parser in this repository.

Taking the dollar column WITHOUT dividing would be worse and louder: for a
40-share lot the per-share cost comes out forty times too large.

Dates are MM/DD/YYYY. Every lot on the four sales this change exists to
import leaves on the same day it was sold, and the DIS sale straddles the
one-year line -- four lots out on 2026-05-14, two of them short. Term comes
from the dates like everywhere else; this export's own split is read only to
be compared against that (see `broker_term`), never to set it.
"""

from __future__ import annotations

from datetime import date, datetime
from pathlib import Path

from broker_readers import (
    READERS,
    BrokerGLUnusable,
    GainLossRow,
    read_csv_rows,
    term_from_realised,
)

# Verbatim from the export. Only what is read is listed; the file has 36.
COL_TICKER = "Ticker"
COL_QUANTITY = "Quantity"
COL_ACQUIRED = "Acquired Date"
COL_SOLD = "Sale Date"
COL_LOT_COST = "Cost Basis USD"
COL_PROCEEDS = "Market Cost/Proceeds USD"
COL_SHORT_TERM = "Short Term Realized Gain Loss USD"
COL_LONG_TERM = "Long Term Realized Gain Loss USD"

_REQUIRED = (
    COL_TICKER, COL_QUANTITY, COL_ACQUIRED, COL_SOLD, COL_LOT_COST,
    COL_PROCEEDS, COL_SHORT_TERM, COL_LONG_TERM,
)


def _parse_date(raw: str) -> date:
    return datetime.strptime(str(raw).strip(), "%m/%d/%Y").date()


def _cost_per_share(row: dict) -> float:
    """The lot's dollar cost over its quantity. See the module docstring.

    Unparseable input is handed to the contract untouched rather than
    defaulted: a cost that quietly becomes 0 reports the entire proceeds as
    gain, which is the failure this whole change exists to stop.
    """
    total = str(row[COL_LOT_COST] or "").replace(",", "").replace("$", "").strip()
    shares = str(row[COL_QUANTITY] or "").replace(",", "").strip()
    try:
        return float(total) / float(shares)
    except (ValueError, ZeroDivisionError):
        return row[COL_LOT_COST]


def read(path: str | Path) -> list[GainLossRow]:
    """The registry entry point: path in, contract rows out.

    A row this reader cannot use is fatal for the whole export, not counted:
    these are the four disposals the change exists to import, all of them
    ordinary brokerage sales with a basis the broker knows. A blank in one of
    them means the export is wrong, and there is no "carry on with three"
    that would be visible in the output.
    """
    rows: list[GainLossRow] = []
    for raw in read_csv_rows(path, required=_REQUIRED):
        ticker = str(raw.get(COL_TICKER, "")).strip()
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
        except ValueError as exc:
            raise BrokerGLUnusable(
                f"{ticker or '<no ticker>'} sold {raw.get(COL_SOLD)}: {exc}"
            ) from exc
    return rows


READERS["chase"] = read
