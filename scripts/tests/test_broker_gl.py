"""Reading acquisition cost off the broker's Gain & Loss statement.

EVERY HEADER BELOW IS COPIED FROM THE REAL EXPORT, not invented. The last
external-file parser in this repo was pinned to a column called `Sell Date`
that does not exist — the real one is `Closed Date` — and eight parsing
tests, two evaluator passes and five mutation probes were all green because
they shared the invented premise with the implementation. The first real
run found no table at all.

The one thing that can go wrong here is which column gets read:

  RSU rows carry `Acquisition Cost Per Share` = 0. The basis is the
  vest-date fair market value, which lands in `Adjusted Cost Basis Per
  Share`. Reading Acquisition gives a cost of zero, so the whole proceeds
  become gain.

  ESPP rows carry `Acquisition Cost Per Share` = the discounted purchase
  price, with the discount recognised as ordinary income. `Adjusted` has
  already added it back. Reading Acquisition understates basis by the
  discount.

Both mistakes push in the same direction — overstating gain — and both
produce an ordinary positive number.
"""

from datetime import date

import openpyxl
import pytest

from broker_gl import BrokerGLUnusable, parse_gain_loss, read_gain_loss, weighted_by_sale_date

# Verbatim from G&L_Expanded.xlsx. Only the columns this parser reads are
# kept; the real file has 47.
HEADERS = [
    "Record Type", "Symbol", "Plan Type", "Quantity", "Date Acquired",
    "Acquisition Cost Per Share", "Adjusted Cost Basis Per Share",
    "Date Sold", "Total Proceeds", "Proceeds Per Share",
    "Discount Amount", "Capital Gains Status",
]

# Shapes taken from the real rows: a Summary line first, RSUs with a zero
# acquisition cost, one ESPP with a discount.
ROWS = [
    ["Summary", "", "", 718, "", "", "", "", "", "", "", ""],
    ["Sell", "EBAY", "RS", 74, "12/15/2024", 0, 63.84, "03/02/2026", 6617.08, 89.42, 0, "Long"],
    ["Sell", "EBAY", "RS", 56, "12/15/2024", 0, 63.84, "03/02/2026", 5007.52, 89.42, 0, "Long"],
    ["Sell", "EBAY", "RS", 36, "03/15/2025", 0, 65.28, "04/06/2026", 3462.77, 96.188056, 0, "Long"],
    ["Sell", "EBAY", "RS", 41, "03/15/2025", 0, 65.28, "04/06/2026", 4022.02, 98.098049, 0, "Long"],
    ["Sell", "EBAY", "ESPP", 100, "10/31/2024", 32.9035, 38.71, "05/01/2026", 10541.78, 105.4178, 5.8065, "Long"],
]


@pytest.fixture()
def workbook(tmp_path):
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "G&L_Expanded"
    ws.append(HEADERS)
    for r in ROWS:
        ws.append(r)
    path = tmp_path / "G&L_Expanded.xlsx"
    wb.save(path)
    return path


class TestParse:
    def test_only_sell_rows_are_read(self, workbook):
        # The Summary row carries a Quantity and nothing else; counting it
        # would inflate every total by the sum of the rows beneath it.
        rows = parse_gain_loss(read_gain_loss(workbook))
        assert len(rows) == 5
        assert {r.ticker for r in rows} == {"EBAY"}

    def test_a_row_carries_its_sale_date_and_quantity(self, workbook):
        rows = parse_gain_loss(read_gain_loss(workbook))
        first = rows[0]
        assert first.sell_date == date(2026, 3, 2)
        assert first.quantity == pytest.approx(74)

    def test_an_rsu_takes_the_adjusted_basis_not_the_zero_acquisition_cost(self, workbook):
        # Acquisition Cost Per Share is 0 for RSUs; the basis is the
        # vest-date FMV in Adjusted. Reading the wrong one makes the whole
        # proceeds look like gain.
        rsu = [r for r in parse_gain_loss(read_gain_loss(workbook)) if r.plan_type == "RS"][0]
        assert rsu.cost_per_share == pytest.approx(63.84)

    def test_an_espp_takes_the_adjusted_basis_not_the_discounted_price(self, workbook):
        # 32.9035 paid + 5.8065 discount recognised as ordinary income =
        # 38.71. Adjusted has already done that sum.
        espp = [r for r in parse_gain_loss(read_gain_loss(workbook)) if r.plan_type == "ESPP"][0]
        assert espp.cost_per_share == pytest.approx(38.71)
        assert espp.cost_per_share != pytest.approx(32.9035)


class TestWeighting:
    def test_one_sale_date_with_several_lots_weights_by_share_count(self, workbook):
        # 36 and 41 shares, both at 65.28 here, but the weighting must be by
        # shares rather than by lot count or a mean of the per-share figures
        # — equal-priced lots would hide the difference.
        by_date = weighted_by_sale_date(parse_gain_loss(read_gain_loss(workbook)))
        assert by_date[("EBAY", "2026-04-06")] == pytest.approx(65.28)

    def test_the_weighting_is_by_shares_not_by_lot(self):
        rows = parse_gain_loss([
            dict(zip(HEADERS,
                     ["Sell", "EBAY", "RS", 1, "01/01/2025", 0, 10.0,
                      "03/02/2026", 100.0, 100.0, 0, "Long"])),
            dict(zip(HEADERS,
                     ["Sell", "EBAY", "RS", 99, "01/01/2025", 0, 20.0,
                      "03/02/2026", 9900.0, 100.0, 0, "Long"])),
        ])
        by_date = weighted_by_sale_date(rows)
        # A mean of the two prices would be 15.0.
        assert by_date[("EBAY", "2026-03-02")] == pytest.approx(19.9)


class TestGates:
    def test_a_missing_file_is_refused(self, tmp_path):
        with pytest.raises(BrokerGLUnusable, match="not found"):
            read_gain_loss(tmp_path / "nope.xlsx")

    def test_a_row_count_that_does_not_match_expectation_is_refused(self, workbook):
        # The caller states what it counted when it planned the run. A
        # mismatch means the export changed underneath that plan.
        with pytest.raises(BrokerGLUnusable, match="5 "):
            parse_gain_loss(read_gain_loss(workbook), expected_rows=99)

    def test_a_blank_adjusted_basis_is_refused_rather_than_read_as_zero(self, workbook):
        # Zero is a usable-looking cost basis: it multiplies, it subtracts,
        # and it reports the entire proceeds as gain.
        raw = read_gain_loss(workbook)
        # raw[0] is the Summary row, which is skipped by design — blanking
        # that one proves nothing. Target the first disposal.
        sells = [r for r in raw if str(r["Record Type"]).strip().lower() == "sell"]
        sells[0]["Adjusted Cost Basis Per Share"] = None
        with pytest.raises(BrokerGLUnusable, match="EBAY"):
            parse_gain_loss(raw)
