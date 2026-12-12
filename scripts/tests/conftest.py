"""Make scripts/ tests importable against backend/'s installed environment.

This project's migration script (scripts/migrate_from_markdown.py) imports
app.models from the backend package. scripts/ is not its own uv project;
tests run against backend/'s virtualenv (see scripts/README or task-8-report.md
for the invocation), and this conftest adds both the backend/ directory (for
`app.models`) and the scripts/ directory (for `migrate_from_markdown`) to
sys.path so imports resolve regardless of the working directory pytest is
invoked from.
"""
import sys
from pathlib import Path

SCRIPTS_DIR = Path(__file__).resolve().parent.parent
BACKEND_DIR = SCRIPTS_DIR.parent / "backend"

for path in (str(SCRIPTS_DIR), str(BACKEND_DIR)):
    if path not in sys.path:
        sys.path.insert(0, path)


# --- shared broker-export fixtures -------------------------------------
#
# HEADERS and ROWS are copied VERBATIM from the real G&L_Expanded.xlsx (only
# the columns any parser reads; the file has 47). The shapes are real too: a
# Summary line with a quantity and nothing identifying, RSUs whose
# acquisition cost is 0, one ESPP carrying a discount.
#
# Copied, not written from the requirement. The last parser in this repo was
# built against an invented header and eight tests, two evaluator rounds and
# five probes were all green on the shared invention.

import pytest

ETRADE_HEADERS = [
    "Record Type", "Symbol", "Plan Type", "Quantity", "Date Acquired",
    "Acquisition Cost Per Share", "Adjusted Cost Basis Per Share",
    "Date Sold", "Total Proceeds", "Proceeds Per Share",
    "Discount Amount", "Capital Gains Status",
]

ETRADE_ROWS = [
    ["Summary", "", "", 718, "", "", "", "", "", "", "", ""],
    ["Sell", "EBAY", "RS", 74, "12/15/2024", 0, 63.84, "03/02/2026", 6617.08, 89.42, 0, "Long"],
    ["Sell", "EBAY", "RS", 56, "12/15/2024", 0, 63.84, "03/02/2026", 5007.52, 89.42, 0, "Long"],
    ["Sell", "EBAY", "RS", 36, "03/15/2025", 0, 65.28, "04/06/2026", 3462.77, 96.188056, 0, "Long"],
    ["Sell", "EBAY", "RS", 41, "03/15/2025", 0, 65.28, "04/06/2026", 4022.02, 98.098049, 0, "Long"],
    ["Sell", "EBAY", "ESPP", 100, "10/31/2024", 32.9035, 38.71, "05/01/2026", 10541.78, 105.4178, 5.8065, "Long"],
]


# CHASE_HEADERS are the 36 columns of realizedGainOrLoss.csv, in order,
# copied from the file itself rather than from the requirement. The real
# export is written with a UTF-8 BOM, which is why the fixture writes one:
# without it the first header reads "﻿Account Name" and the required
# column check fails for a reason that looks nothing like an encoding.
CHASE_HEADERS = [
    "Account Name", "Account Number", "Account Type", "Description", "CUSIP",
    "Ticker", "Quantity", "Acquired Date", "Sale Date", "Trade Currency",
    "Market Cost/Proceeds USD", "Market Cost/Proceeds Local", "Cost Basis USD",
    "Cost Basis Local", "Unit Cost Basis", "Original Cost", "Cost Source",
    "Unit Sale Price", "Short Term Realized Gain Loss USD",
    "Short Term Realized Gain Loss Local",
    "Original Short Term Realized Gain Loss USD",
    "Long Term Realized Gain Loss USD", "Long Term Realized Gain Loss Local",
    "Original Long Term Realized Gain Loss USD", "FX Realized Gain Loss USD",
    "FX Realized Gain Loss", "Local Ordinary Income Gain USD",
    "Ordinary Income Gain Local", "Total Realized Gain Loss USD",
    "Total Realized Gain Loss Local", "Total Realized Gain Loss %",
    "Disallowed Loss", "Disclaimers-Cost", "Disclaimers-Sold Date",
    "Disclaimers-Acquisition Date", "Security Type",
]


def _rounded_unit(lot_total, quantity):
    """`Unit Cost Basis` as the real export writes it: TWO DECIMALS.

    This is the whole reason the fixture takes a lot total and derives the
    unit column rather than the other way round. Deriving the total from an
    exact unit price makes the two columns agree to the last digit, and a
    sample where they agree cannot tell a reader that takes the rounded one
    from a reader that takes the authoritative one.

    On the real file the difference is 0.0019 per share on MCHI -- about
    eighteen cents on the lot, and a per-share figure that still looks
    completely ordinary.
    """
    try:
        return f"{float(lot_total) / float(quantity):.2f}"
    except (ValueError, ZeroDivisionError):
        return ""


def _chase_row(*, ticker, quantity, acquired, sold, lot_total, short, long,
               proceeds="", unit_cost=None):
    """One tax-lot line, filled the way the real export fills it.

    Only seven cells carry anything a reader looks at; the other 29 are
    present because a reader that silently tolerates a 7-column file would
    also tolerate the real one having been truncated.
    """
    row = {h: "" for h in CHASE_HEADERS}
    row.update({
        "Account Name": "Self-Directed",
        "Account Type": "Brokerage",
        "Ticker": ticker,
        "Quantity": quantity,
        "Acquired Date": acquired,
        "Sale Date": sold,
        # Cost Basis USD is the authoritative dollar figure; Unit Cost Basis
        # is it divided by the quantity and ROUNDED TO TWO DECIMALS for
        # display. Both are filled because the real export fills both, and
        # the reader has to take the right one.
        "Cost Basis USD": lot_total,
        "Unit Cost Basis": (
            _rounded_unit(lot_total, quantity) if unit_cost is None else unit_cost
        ),
        "Market Cost/Proceeds USD": proceeds,
        "Short Term Realized Gain Loss USD": short,
        "Long Term Realized Gain Loss USD": long,
        "Security Type": "stock",
    })
    return [row[h] for h in CHASE_HEADERS]


# One sale straddling the one-year line, which is the whole point of the
# sample: the four lots go out on the same day and must not come back as one
# term. Dates are the real DIS lot dates (they are already written down in
# the requirements); quantities and costs are invented.
CHASE_ROWS = [
    # 18.06 / 0.2007 = 89.9850..., which the export rounds to 89.99 in the
    # unit column. The two columns disagree here on purpose.
    _chase_row(ticker="DIS", quantity="0.2007", acquired="07/25/2024",
               sold="05/14/2026", lot_total="18.06", proceeds="21.23",
               short="0", long="-4.82"),
    _chase_row(ticker="DIS", quantity="0.1864", acquired="01/16/2025",
               sold="05/14/2026", lot_total="20.17", proceeds="19.71",
               short="0", long="-0.46"),
    _chase_row(ticker="DIS", quantity="0.1665", acquired="07/23/2025",
               sold="05/14/2026", lot_total="20.26", proceeds="17.61",
               short="-2.65", long="0"),
    _chase_row(ticker="DIS", quantity="0.2678", acquired="01/15/2026",
               sold="05/14/2026", lot_total="30.52", proceeds="28.32",
               short="-2.20", long="0"),
]


def _write_csv(path, headers, rows):
    import csv

    # utf-8-sig: both real exports carry a BOM.
    with open(path, "w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(headers)
        writer.writerows(rows)
    return path


@pytest.fixture()
def chase_row():
    """Build one Chase line, for the cases that need a lot the sample lacks."""
    return _chase_row


@pytest.fixture()
def chase_csv(tmp_path):
    return _write_csv(tmp_path / "realizedGainOrLoss.csv", CHASE_HEADERS, CHASE_ROWS)


@pytest.fixture()
def write_chase_csv(tmp_path):
    """A Chase export with the headers or rows altered, for the refusal cases."""
    def _write(headers=CHASE_HEADERS, rows=CHASE_ROWS, name="realizedGainOrLoss.csv"):
        return _write_csv(tmp_path / name, headers, rows)

    return _write


# FIDELITY_HEADERS are the 9 columns of Portfolio_Closed_Lots_*.csv, copied
# from the file. `Symbol(CUSIP)` really is one merged column, and the term
# columns really do hold " --" (leading space) for every one of the 65 real
# lots -- a Roth is not classified for tax, so the broker leaves it blank.
FIDELITY_HEADERS = [
    "Symbol(CUSIP)", "Security description", "Date acquired", "Date sold",
    "Quantity", "Cost basis", "Proceeds", "Short-term gain/loss",
    "Long-term gain/loss",
]

# Every row says long in the term columns, exactly as the real export does.
# Two of these were held under a week. One carries the literal `$0.00` basis
# that nine real rows carry.
FIDELITY_ROWS = [
    ["EOSE(29415C101)", "EOS ENERGY ENTERPRISES INC COM CL A", "2026-06-17",
     "2026-06-23", "100", "$794.99", "$645.99", " --", " -$149.00"],
    ["GLW(219350105)", "CORNING INC", "2025-07-10", "2026-07-17", "20",
     "$1,000.00", "$1,200.00", " --", "$200.00"],
    ["FXAIX(315911750)", "FIDELITY 500 INDEX FUND", "2024-12-20", "2026-04-17",
     "0.116", "$0.00", "$28.73", " --", "$28.73"],
]


@pytest.fixture()
def fidelity_csv(tmp_path):
    return _write_csv(
        tmp_path / "Portfolio_Closed_Lots_Aug-13-2026.csv",
        FIDELITY_HEADERS,
        FIDELITY_ROWS,
    )


@pytest.fixture()
def write_fidelity_csv(tmp_path):
    def _write(headers=FIDELITY_HEADERS, rows=FIDELITY_ROWS,
               name="Portfolio_Closed_Lots_Aug-13-2026.csv"):
        return _write_csv(tmp_path / name, headers, rows)

    return _write


@pytest.fixture()
def etrade_workbook(tmp_path):
    import openpyxl

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "G&L_Expanded"
    ws.append(ETRADE_HEADERS)
    for row in ETRADE_ROWS:
        ws.append(row)
    path = tmp_path / "G&L_Expanded.xlsx"
    wb.save(path)
    return path
