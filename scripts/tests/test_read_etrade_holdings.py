"""Reading E*TRADE's holdings export into one cost basis and one share count.

The headers below are copied VERBATIM from the real
`ByBenefitType_expanded.xlsx`, all 24 ESPP columns and all 62 RSU columns in
order. Copied, not written from the requirement: the last parser in this
repository was built against an invented header and eight tests, two
evaluator rounds and five probes were all green on the shared invention.

Two properties of the real file drive the shape of these fixtures.

The RSU sheet REPEATS column names. `Sellable Qty.` appears three times
(indices 9, 28, 32) and `Est. Cost Basis (per share):` carries a trailing
colon. A single `{header: index}` map silently keeps only the last of each,
so the parser has to locate columns per `Record Type`, and these fixtures
exist to hold it to that.

Every one of the six real ESPP lots has `Purchase Date FMV` ABOVE
`Grant Date FMV`, which makes `min(grant, purchase)` and "always grant"
indistinguishable on real data. One fixture below reverses the inequality;
without it the rule is untested.
"""

from pathlib import Path

import openpyxl
import pytest

from read_etrade_holdings import HoldingsUnusable, merge_into, read_holdings

ESPP_HEADERS = [
    "Record Type", "Symbol", "Purchase Date", "Purchase Price",
    "Purchased Qty.", "Tax Collection Shares", "Net Shares", "Sellable Qty.",
    "Expected Gain/Loss", "Est. Market Value", "Grant Date",
    "Pending Sale Qty.", "Blocked Qty.", "Transferable Date",
    "First Sellable Date", "Discount Percent", "Grant Date FMV",
    "Purchase Date FMV", "Est. Cost Basis (per share):",
    "Est. Taxable Gain/Loss (per share):", "Tax Status", "Blocked",
    "Blocked Type", "Contribution Source",
]

RSU_HEADERS = [
    "Record Type", "Symbol", "Grant Date", "Settlement Type", "Granted Qty.",
    "Withheld Qty.", "Vested Qty.", "Unvested Qty.",
    "Deferred / Pending Release Qty.", "Sellable Qty.", "Est. Market Value",
    "Grant Number", "Cancelled Qty.", "Pending Sale Qty.", "Blocked Qty.",
    "Type", "Class", "Status", "Vest Period", "Vest Date", "Deferred Until",
    "Granted Qty.", "Other Reason for cancelled qty", "Cancelled Qty.",
    "Date Cancelled", "Vested Qty.", "Released Qty", "Released Amount",
    "Sellable Qty.", "Blocked Qty.", "Blocked Share Qty.", "Total Taxes Paid",
    "Sellable Qty.", "Pending Sale Qty.", "Sellable Est. Market Value",
    "Est. Cost Basis (per share):", "Est. Taxable Gain/Loss (per share):",
    "Tax Status", "Shares Traded for taxes", "Tax Status", "Tax Description",
    "Taxable Gain", "Effective Tax Rate", "Withholding Amount",
    "Total Estimated Tax Withholding", "Dividend", "Dividend Record Date",
    "Dividend Payable Date", "Dividend Cancel Date", "Dividend Release Date",
    "Dividend Type", "Dividend Per Share", "Dividend Market Value",
    "Dividend Cash", "Dividend Share", "Release Dividend Shares",
    "Dividend Fractional Shares Remaining", "Dividend Market Value at Release",
    "Cash-in-Lieu", "Blocked", "Blocked Type", "Release Date",
]


def espp_row(
    *,
    symbol="EBAY",
    date="31-OCT-2019",
    purchase_price=25.092,
    purchased=393,
    net=None,
    sellable=393,
    grant_fmv=29.52,
    purchase_fmv=35.25,
):
    """One `Purchase` line.

    `Est. Cost Basis (per share):` is DERIVED here, in the direction the real
    file derives it: E*TRADE fills it with grant FMV for a qualifying lot and
    purchase FMV for one still inside the holding period. The parser must not
    read it at all, and a fixture that computed it the way the parser does
    would make that untestable.
    """
    row = [None] * len(ESPP_HEADERS)
    row[0] = "Purchase"
    row[1] = symbol
    row[2] = date
    row[3] = purchase_price
    row[4] = purchased
    row[5] = 0
    row[6] = purchased if net is None else net
    row[7] = sellable
    row[10] = "01-NOV-2018"
    row[11] = 0
    row[15] = "15%"
    row[16] = f"${grant_fmv}"
    row[17] = f"${purchase_fmv}"
    row[18] = grant_fmv if purchase_fmv > grant_fmv else purchase_fmv
    return row


def rsu_grant_row(*, symbol="EBAY", granted=1066, vested=1066, sellable=130):
    row = [None] * len(RSU_HEADERS)
    row[0] = "Grant"
    row[1] = symbol
    row[2] = "01-APR-2022"
    row[4] = granted
    row[6] = vested
    row[7] = 0
    row[9] = sellable
    row[15] = "RSU"
    return row


def rsu_sellable_row(*, sellable=44, basis=90.36):
    """A `Sellable Shares` line: shares at index 32, basis at index 35.

    Note indices 9 and 28 also carry a column called `Sellable Qty.`. They
    are left empty here on purpose — a parser that resolves the name to
    either of them reads nothing and reports zero shares.
    """
    row = [None] * len(RSU_HEADERS)
    row[0] = "Sellable Shares"
    row[32] = sellable
    row[33] = 0
    row[35] = basis
    return row


def workbook(tmp_path, espp_rows=(), rsu_rows=(), name="holdings.xlsx"):
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "ESPP"
    ws.append(ESPP_HEADERS)
    for r in espp_rows:
        ws.append(r)

    rs = wb.create_sheet("Restricted Stock")
    rs.append(RSU_HEADERS)
    for r in rsu_rows:
        rs.append(r)

    path = tmp_path / name
    wb.save(path)
    return path


class TestTheEsppSheet:
    def test_reads_shares_and_both_fair_market_values_per_lot(self, tmp_path):
        path = workbook(
            tmp_path,
            espp_rows=[
                espp_row(date="31-OCT-2019", sellable=393, grant_fmv=29.52, purchase_fmv=35.25),
                espp_row(date="30-APR-2025", purchased=476, sellable=476, grant_fmv=38.71, purchase_fmv=68.16),
            ],
        )

        holdings = read_holdings(path)
        espp = [b for b in holdings.batches if b.kind == "espp"]

        assert len(espp) == 2
        assert espp[0].shares == pytest.approx(393)
        assert espp[0].grant_fmv == pytest.approx(29.52)
        assert espp[0].purchase_fmv == pytest.approx(35.25)
        assert espp[1].shares == pytest.approx(476)
        assert espp[1].grant_fmv == pytest.approx(38.71)


class TestTheEsppBasisRule:
    """min(grant, purchase), and the fixture that makes it testable.

    On the real file this test is impossible to write: all six lots have
    purchase FMV above grant FMV, so `min(grant, purchase)` and "always
    grant FMV" agree everywhere. The lot below reverses the inequality --
    the price fell during the offering period -- which is the only shape
    that separates the rule from its wrong twin.
    """

    def test_takes_grant_fmv_when_the_price_rose(self, tmp_path):
        path = workbook(
            tmp_path,
            espp_rows=[espp_row(grant_fmv=38.71, purchase_fmv=81.31, sellable=170)],
        )

        batch = read_holdings(path).batches[0]

        assert batch.basis == pytest.approx(38.71)

    def test_takes_purchase_fmv_when_the_price_fell(self, tmp_path):
        path = workbook(
            tmp_path,
            espp_rows=[espp_row(grant_fmv=38.71, purchase_fmv=30.00, sellable=170)],
        )

        batch = read_holdings(path).batches[0]

        assert batch.basis == pytest.approx(30.00)

    def test_never_reads_the_brokers_own_estimate(self, tmp_path):
        # That column is recomputed from tax status -- on 2026-10-31 it
        # changes by itself, moving the average $7,242 with no transaction.
        # Here it is set to a value neither FMV would produce, so a parser
        # reading it is caught rather than merely suspected.
        row = espp_row(grant_fmv=38.71, purchase_fmv=81.31, sellable=170)
        row[18] = 999.99
        path = workbook(tmp_path, espp_rows=[row])

        batch = read_holdings(path).batches[0]

        assert batch.basis == pytest.approx(38.71)


class TestShareCounts:
    """Sellable only. Purchased and Net Shares are historical quantities.

    On the real file the 31-OCT-2024 lot reads Purchased 154 / Net 154 /
    Sellable 54, and the owner confirmed the missing 100 were sold. Neither
    `Blocked Qty.` nor `Pending Sale Qty.` accounts for them -- only
    `Sellable Qty.` reflects what is actually held.
    """

    def test_uses_sellable_not_purchased_or_net(self, tmp_path):
        path = workbook(
            tmp_path,
            espp_rows=[espp_row(purchased=154, net=154, sellable=54)],
        )

        holdings = read_holdings(path)

        assert holdings.shares == pytest.approx(54)
        # Both halves. Asserting only the 54 would pass for an implementation
        # that read Net Shares and happened to be handed a lot where they
        # agree; this file's whole hazard is that they usually do.
        assert holdings.shares != pytest.approx(154)

    def test_a_batch_with_nothing_sellable_leaves_the_average_alone(self, tmp_path):
        held = espp_row(sellable=100, grant_fmv=20.0, purchase_fmv=50.0)
        sold_out = espp_row(purchased=400, net=400, sellable=0,
                            grant_fmv=90.0, purchase_fmv=95.0)

        with_it = read_holdings(workbook(tmp_path, espp_rows=[held, sold_out]))
        without = read_holdings(workbook(tmp_path, espp_rows=[held], name="b.xlsx"))

        # Equality of the AVERAGE, not merely of the share count: dropping the
        # batch from the numerator while leaving it in the denominator would
        # still report 100 shares, and only the average catches it.
        assert with_it.avg_cost == pytest.approx(without.avg_cost)
        assert with_it.shares == pytest.approx(100)

    def test_weights_the_average_by_shares(self, tmp_path):
        path = workbook(
            tmp_path,
            espp_rows=[
                espp_row(sellable=300, grant_fmv=10.0, purchase_fmv=99.0),
                espp_row(sellable=100, grant_fmv=50.0, purchase_fmv=99.0),
            ],
        )

        holdings = read_holdings(path)

        assert holdings.shares == pytest.approx(400)
        assert holdings.avg_cost == pytest.approx((300 * 10.0 + 100 * 50.0) / 400)


class TestTheRestrictedStockSheet:
    """Located per Record Type, because the column names repeat.

    `Sellable Qty.` appears at indices 9, 28 and 32. The fixtures leave 9 and
    28 empty on the `Sellable Shares` lines, so a parser that resolves the
    name to either of them reads nothing and reports zero shares.
    """

    def test_reads_vest_tranches_not_the_grant_summary(self, tmp_path):
        path = workbook(
            tmp_path,
            rsu_rows=[
                rsu_grant_row(granted=1066, vested=1066, sellable=130),
                rsu_sellable_row(sellable=44, basis=90.36),
                rsu_sellable_row(sellable=41, basis=91.34),
                rsu_sellable_row(sellable=45, basis=82.59),
            ],
        )

        holdings = read_holdings(path)
        rsu = [b for b in holdings.batches if b.kind == "rsu"]

        assert len(rsu) == 3
        assert holdings.shares == pytest.approx(130)
        assert rsu[0].basis == pytest.approx(90.36)

    def test_cumulative_vested_is_not_the_holding(self, tmp_path):
        # 1066 vested over the years, 130 still at the broker. The rest were
        # sold or withheld at vest and must not come back.
        path = workbook(
            tmp_path,
            rsu_rows=[
                rsu_grant_row(granted=1066, vested=1066, sellable=130),
                rsu_sellable_row(sellable=130, basis=90.36),
            ],
        )

        assert read_holdings(path).shares == pytest.approx(130)

    def test_espp_and_rsu_share_one_weighted_average(self, tmp_path):
        path = workbook(
            tmp_path,
            espp_rows=[espp_row(sellable=200, grant_fmv=10.0, purchase_fmv=99.0)],
            rsu_rows=[
                rsu_grant_row(sellable=100),
                rsu_sellable_row(sellable=100, basis=50.0),
            ],
        )

        holdings = read_holdings(path)

        assert holdings.shares == pytest.approx(300)
        assert holdings.avg_cost == pytest.approx((200 * 10.0 + 100 * 50.0) / 300)


class TestItRefusesRatherThanGuesses:
    def test_two_symbols_stop_the_run(self, tmp_path):
        # A weighted average is a statement about ONE (ticker, account).
        # Mixing two produces a perfectly ordinary number that nothing
        # downstream can tell is wrong.
        path = workbook(
            tmp_path,
            espp_rows=[espp_row(symbol="EBAY"), espp_row(symbol="PYPL")],
        )

        with pytest.raises(HoldingsUnusable) as exc:
            read_holdings(path)

        assert "EBAY" in str(exc.value)
        assert "PYPL" in str(exc.value)

    def test_one_symbol_parses(self, tmp_path):
        path = workbook(tmp_path, espp_rows=[espp_row(), espp_row(sellable=100)])

        assert read_holdings(path).symbol == "EBAY"

    def test_a_removed_column_stops_the_run(self, tmp_path):
        # Columns are read by index, and an index is exactly what shifts
        # when the broker drops a column. Without the name check the parser
        # would keep going and read the neighbour.
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.title = "ESPP"
        ws.append(ESPP_HEADERS[:16] + ESPP_HEADERS[17:])
        rs = wb.create_sheet("Restricted Stock")
        rs.append(RSU_HEADERS)
        path = tmp_path / "short.xlsx"
        wb.save(path)

        with pytest.raises(HoldingsUnusable) as exc:
            read_holdings(path)

        assert "Grant Date FMV" in str(exc.value)


class TestMalformedInputStops:
    """Every refusal is HoldingsUnusable, never a raw ValueError or KeyError.

    A bare ValueError from float() reads as a bug in the script. This file's
    whole job is to say "the export cannot be used" loudly enough that no
    number gets produced from it.
    """

    def test_a_currency_formatted_rsu_basis_is_read(self, tmp_path):
        # The ESPP FMV columns arrive as "$29.52" and the RSU basis column
        # arrives bare, but nothing in the export guarantees that stays
        # true -- they are the same column name in the same workbook.
        row = rsu_sellable_row(sellable=100, basis=90.36)
        row[35] = "$90.36"
        path = workbook(
            tmp_path,
            rsu_rows=[rsu_grant_row(sellable=100), row],
        )

        assert read_holdings(path).batches[0].basis == pytest.approx(90.36)

    def test_an_unparseable_number_stops_the_run(self, tmp_path):
        row = espp_row(sellable=100)
        row[16] = "n/a"
        path = workbook(tmp_path, espp_rows=[row])

        with pytest.raises(HoldingsUnusable):
            read_holdings(path)

    def test_a_missing_sheet_stops_the_run(self, tmp_path):
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.title = "ESPP"
        ws.append(ESPP_HEADERS)
        ws.append(espp_row(sellable=100))
        path = tmp_path / "no-rsu.xlsx"
        wb.save(path)

        with pytest.raises(HoldingsUnusable) as exc:
            read_holdings(path)

        assert "Restricted Stock" in str(exc.value)

    def test_an_export_with_no_holdings_stops_the_run(self, tmp_path):
        # Headers only. Averaging nothing is a division by zero, and
        # returning 0.00 would be a cost basis somebody might act on.
        path = workbook(tmp_path)

        with pytest.raises(HoldingsUnusable):
            read_holdings(path)


class TestEveryInputPathRefusesTheSameWay:
    """The guard has to cover the whole input surface, not the parts I thought of.

    The first version routed the FMV columns through _money() and left share
    counts and the file open itself on bare float()/openpyxl calls -- so the
    same malformed export raised HoldingsUnusable or ValueError depending on
    which cell was bad. Two error contracts in one module is worse than one
    bad contract: callers write handling for whichever they happened to hit.
    """

    def test_a_malformed_espp_share_count_stops_the_run(self, tmp_path):
        row = espp_row(sellable=100)
        row[7] = "n/a"
        path = workbook(tmp_path, espp_rows=[row])

        with pytest.raises(HoldingsUnusable):
            read_holdings(path)

    def test_a_malformed_rsu_share_count_stops_the_run(self, tmp_path):
        row = rsu_sellable_row(sellable=100, basis=90.36)
        row[32] = "see note"
        path = workbook(tmp_path, rsu_rows=[rsu_grant_row(sellable=100), row])

        with pytest.raises(HoldingsUnusable):
            read_holdings(path)

    def test_a_missing_file_stops_the_run(self, tmp_path):
        with pytest.raises(HoldingsUnusable) as exc:
            read_holdings(tmp_path / "not-here.xlsx")

        assert "not-here.xlsx" in str(exc.value)

    def test_a_file_that_is_not_a_workbook_stops_the_run(self, tmp_path):
        path = tmp_path / "actually.txt"
        path.write_text("ticker,account\nEBAY,ETRADE\n", encoding="utf-8")

        with pytest.raises(HoldingsUnusable):
            read_holdings(path)

    def test_a_missing_espp_sheet_stops_the_run(self, tmp_path):
        # The RSU-only case was covered; this is its mirror. Averaging one
        # half of a position silently reports the wrong basis.
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.title = "Restricted Stock"
        ws.append(RSU_HEADERS)
        path = tmp_path / "no-espp.xlsx"
        wb.save(path)

        with pytest.raises(HoldingsUnusable) as exc:
            read_holdings(path)

        assert "ESPP" in str(exc.value)


class TestBlankIsNotZero:
    """A blank share count is zero; a blank price is a refusal.

    The asymmetry is about what zero DOES. A batch with no shares drops out
    of both sides of the weighted average, so a blank changes nothing. A
    batch with shares and a $0 basis enters the average and pulls it down
    with nothing on screen to show it.

    One commit had a single gate returning 0.0 for every blank cell. The
    share column's sensible default had been carried into the FMV columns,
    where it is a silent wrong answer, and no case here covered it: every
    malformed-input test used a non-numeric STRING, never an empty cell.
    """

    def test_a_blank_grant_fmv_is_refused(self, tmp_path):
        row = espp_row(sellable=100)
        row[16] = None
        with pytest.raises(HoldingsUnusable) as exc:
            read_holdings(workbook(tmp_path, espp_rows=[row]))
        assert "Grant Date FMV" in str(exc.value)

    def test_a_blank_purchase_fmv_is_refused(self, tmp_path):
        row = espp_row(sellable=100)
        row[17] = ""
        with pytest.raises(HoldingsUnusable) as exc:
            read_holdings(workbook(tmp_path, espp_rows=[row]))
        assert "Purchase Date FMV" in str(exc.value)

    def test_a_blank_rsu_basis_is_refused(self, tmp_path):
        row = rsu_sellable_row(sellable=100, basis=90.36)
        row[35] = None
        with pytest.raises(HoldingsUnusable):
            read_holdings(workbook(tmp_path, rsu_rows=[rsu_grant_row(), row]))

    def test_a_blank_espp_share_count_leaves_the_average_alone(self, tmp_path):
        held = espp_row(sellable=100, grant_fmv=20.0, purchase_fmv=50.0)
        blank = espp_row(sellable=100, grant_fmv=90.0, purchase_fmv=95.0)
        blank[7] = None

        with_it = read_holdings(workbook(tmp_path, espp_rows=[held, blank]))
        without = read_holdings(workbook(tmp_path, espp_rows=[held], name="b.xlsx"))

        # The AVERAGE, not just the count: a blank left in the denominator
        # still reports 100 shares while diluting the basis.
        assert with_it.avg_cost == pytest.approx(without.avg_cost)
        assert with_it.shares == pytest.approx(100)

    def test_a_blank_rsu_share_count_leaves_the_average_alone(self, tmp_path):
        held = rsu_sellable_row(sellable=100, basis=20.0)
        blank = rsu_sellable_row(sellable=100, basis=90.0)
        blank[32] = ""

        with_it = read_holdings(
            workbook(tmp_path, rsu_rows=[rsu_grant_row(), held, blank])
        )
        without = read_holdings(
            workbook(tmp_path, rsu_rows=[rsu_grant_row(), held], name="b.xlsx")
        )

        assert with_it.avg_cost == pytest.approx(without.avg_cost)


class TestBatchLabels:
    def test_an_rsu_label_does_not_pass_off_a_price_as_a_date(self, tmp_path):
        # It read `vest@{basis}`, rendering as "vest@90.36" -- a label that
        # looks like a date field holding a dollar figure. Vest Date (col 19)
        # is empty on every Sellable Shares row in the real export, so the
        # honest label names what it actually has.
        path = workbook(
            tmp_path, rsu_rows=[rsu_grant_row(), rsu_sellable_row(basis=90.36)]
        )

        label = read_holdings(path).batches[0].label

        assert "vest@" not in label
        assert "90.36" in label


# --- writing the answer back into the reconciliation sheet --------------


def sheet(tmp_path, rows, name="broker_costs.csv", with_source=True):
    """A reconciliation CSV as `--emit-template` writes one.

    Written through the csv module for the same reason the reader reads it
    through one: a production account really is called
    `Chase 个人应税账户`, and a comma inside an account name is the case
    where hand-rolled splitting and quoting disagree.
    """
    import csv

    path = tmp_path / name
    with path.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.writer(fh, lineterminator="\n")
        header = ["ticker", "account", "broker_avg_cost"]
        if with_source:
            # Since acquisition-cost-import the writer refuses a sheet that
            # cannot record where a figure came from. `with_source=False`
            # exists for the one case that asserts that refusal.
            header.append("basis_source")
            rows = [list(r) + [""] for r in rows]
        writer.writerow(header)
        writer.writerows(rows)
    return path


class TestMergingIntoTheReconciliationSheet:
    def test_fills_the_named_row_and_leaves_every_other_line_byte_for_byte(
        self, tmp_path
    ):
        path = sheet(
            tmp_path,
            [
                ["KWEB", "E*TRADE 个人应税账户", "31.52"],
                ["EBAY", "E*TRADE 个人应税账户", ""],
                ["PLTR", "Chase 个人应税账户", "134.17"],
            ],
        )
        before = path.read_text(encoding="utf-8").splitlines()

        merge_into(path, ticker="EBAY", account="E*TRADE 个人应税账户",
                   avg_cost=45.5937)

        after = path.read_text(encoding="utf-8").splitlines()
        # Every line except the target, verbatim. Asserting only that the
        # target changed would pass an implementation that also reformatted,
        # requoted or reordered the rows around it.
        assert [after[0], after[1], after[3]] == [before[0], before[1], before[3]]
        assert after[2] == "EBAY,E*TRADE 个人应税账户,45.5937,computed_holdings"

    def test_an_overwrite_shows_the_old_value_next_to_the_new_one(self, tmp_path):
        path = sheet(tmp_path, [["EBAY", "E*TRADE 个人应税账户", "48.3557"]])

        report = merge_into(path, ticker="EBAY", account="E*TRADE 个人应税账户",
                            avg_cost=45.5937)

        # Landing the new value is not enough: this cell exists BECAUSE a
        # cost basis moved once without anyone noticing. A silent overwrite
        # is the failure this script was written to end.
        assert "48.3557" in report
        assert "45.5937" in report

    def test_an_account_name_that_is_not_in_the_sheet_stops_without_writing(
        self, tmp_path
    ):
        # `E*TRADE` vs `ETRADE` cost this repository a debugging session once
        # already. A near miss must not be resolved by guessing, and must not
        # append a row either -- an appended row reconciles against nothing.
        path = sheet(tmp_path, [["EBAY", "E*TRADE 个人应税账户", ""]])
        before = path.read_text(encoding="utf-8")

        with pytest.raises(HoldingsUnusable) as err:
            merge_into(path, ticker="EBAY", account="ETRADE 个人应税账户",
                       avg_cost=45.5937)

        assert "ETRADE 个人应税账户" in str(err.value)
        assert path.read_text(encoding="utf-8") == before

    def test_the_written_sheet_reads_back_through_the_reconciler(self, tmp_path):
        # An account name with a comma in it is the case where hand-rolled
        # writing and the reader's csv parsing disagree, and the disagreement
        # is invisible: the row comes back under a key nobody looks up, which
        # is indistinguishable from a row not filled in yet.
        from reconcile_cost_basis import read_broker_costs

        path = sheet(tmp_path, [["EBAY", "E*TRADE, taxable", ""]])

        merge_into(path, ticker="EBAY", account="E*TRADE, taxable",
                   avg_cost=45.5937)

        assert read_broker_costs(path) == {("EBAY", "E*TRADE, taxable"): 45.5937}

    def test_a_sheet_the_reconciler_cannot_read_is_not_written_at_all(
        self, tmp_path
    ):
        # The sheet already disagrees with itself (one lot, two rows), so the
        # reader refuses it. Writing anyway would leave the owner's sheet in
        # a state the tool that consumes it rejects -- and the tool that broke
        # it would have reported success.
        path = sheet(
            tmp_path,
            [
                ["EBAY", "E*TRADE 个人应税账户", ""],
                ["EBAY", "E*TRADE 个人应税账户", "40.00"],
            ],
        )
        before = path.read_text(encoding="utf-8")

        with pytest.raises(HoldingsUnusable):
            merge_into(path, ticker="EBAY", account="E*TRADE 个人应税账户",
                       avg_cost=45.5937)

        assert path.read_text(encoding="utf-8") == before

    def test_a_non_finite_average_is_refused_rather_than_written(self, tmp_path):
        # `float('nan') <= 0` is False, so a naive positive check lets NaN
        # through; it then lands in the sheet, propagates through the
        # reconciliation arithmetic and produces a total nobody can trace
        # back to a row.
        path = sheet(tmp_path, [["EBAY", "E*TRADE 个人应税账户", "48.3557"]])
        before = path.read_text(encoding="utf-8")

        with pytest.raises(HoldingsUnusable):
            merge_into(path, ticker="EBAY", account="E*TRADE 个人应税账户",
                       avg_cost=float("nan"))

        assert path.read_text(encoding="utf-8") == before


class TestItRunsTheWayItIsDocumented:
    """The docstring's command line, actually executed.

    Through subprocess and from backend/, because that is the only shape
    that catches it: every test above imports the module through a conftest
    that has already repaired sys.path. A script in this repository shipped
    with 28 green tests and a documented invocation that could not start.
    """

    def test_invoking_the_file_directly_from_backend_prints_the_answer(
        self, tmp_path
    ):
        import subprocess
        import sys as _sys

        book = workbook(
            tmp_path,
            espp_rows=[espp_row(sellable=100, grant_fmv=20.0, purchase_fmv=30.0)],
            rsu_rows=[rsu_grant_row(), rsu_sellable_row(sellable=100, basis=40.0)],
        )
        script = Path(__file__).resolve().parent.parent / "read_etrade_holdings.py"

        proc = subprocess.run(
            [_sys.executable, str(script), str(book)],
            cwd=str(Path(__file__).resolve().parents[2] / "backend"),
            capture_output=True,
            text=True,
        )

        assert proc.returncode == 0, proc.stderr
        # 100 @ 20 and 100 @ 40 -> 30.0000 across 200 shares.
        assert "30.0000" in proc.stdout
        assert "200" in proc.stdout

    def test_it_prints_every_batch_rather_than_the_average_alone(self, tmp_path):
        # A weighted average hides a single wrong batch: the total stays
        # plausible while one lot's basis is nonsense. The owner checks this
        # against the brokerage screen line by line, so the lines have to be
        # there.
        import subprocess
        import sys as _sys

        book = workbook(
            tmp_path,
            espp_rows=[
                espp_row(date="31-OCT-2019", sellable=393, grant_fmv=29.52,
                         purchase_fmv=35.25),
                espp_row(date="30-APR-2025", sellable=476, grant_fmv=38.71,
                         purchase_fmv=68.16),
            ],
            rsu_rows=[rsu_grant_row(), rsu_sellable_row(sellable=44, basis=90.36)],
        )
        script = Path(__file__).resolve().parent.parent / "read_etrade_holdings.py"

        out = subprocess.run(
            [_sys.executable, str(script), str(book)],
            cwd=str(Path(__file__).resolve().parents[2] / "backend"),
            capture_output=True,
            text=True,
        ).stdout

        assert "31-OCT-2019" in out
        assert "30-APR-2025" in out
        assert "393" in out and "476" in out and "44" in out
        assert "29.52" in out and "38.71" in out and "90.36" in out


class TestTheMergeRecordsWhereTheFigureCameFrom:
    """`--merge-into` writes the value AND its provenance, or neither.

    This figure is `min(grant FMV, purchase FMV)` computed from a holdings
    export. It is deliberately NOT what the broker's screen says -- that
    column is recomputed from tax status and moves on its own. A later reader
    who takes it for a screen-read figure would try to verify it against a
    number it was never meant to equal.
    """

    def test_it_writes_computed_holdings_beside_the_value(self, tmp_path):
        import csv

        path = tmp_path / "broker.csv"
        with path.open("w", encoding="utf-8", newline="") as fh:
            w = csv.writer(fh, lineterminator="\n")
            w.writerow(["ticker", "account", "broker_avg_cost", "basis_source"])
            w.writerow(["KWEB", "E*TRADE 个人应税账户", "31.52", "broker_sheet"])
            w.writerow(["EBAY", "E*TRADE 个人应税账户", "", ""])
        before = path.read_text(encoding="utf-8").splitlines()

        merge_into(path, ticker="EBAY", account="E*TRADE 个人应税账户",
                   avg_cost=45.5937)

        after = path.read_text(encoding="utf-8").splitlines()
        assert after[2] == "EBAY,E*TRADE 个人应税账户,45.5937,computed_holdings"
        # The other rows keep their own provenance, untouched.
        assert [after[0], after[1]] == [before[0], before[1]]

    def test_a_sheet_without_the_column_is_refused_rather_than_left_silent(
        self, tmp_path
    ):
        # Writing the value alone would record a computed figure as though
        # somebody had read it off a screen -- the one confusion this column
        # exists to prevent. Adding the column here instead would rewrite
        # every line of a sheet the owner filled in by hand.
        path = sheet(tmp_path, [["EBAY", "E*TRADE 个人应税账户", ""]],
                     with_source=False)
        before = path.read_text(encoding="utf-8")

        with pytest.raises(HoldingsUnusable) as err:
            merge_into(path, ticker="EBAY", account="E*TRADE 个人应税账户",
                       avg_cost=45.5937)

        assert "basis_source" in str(err.value)
        assert path.read_text(encoding="utf-8") == before
