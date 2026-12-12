"""Taking a cost basis from positions.md -- a file this repo does not own.

Two things are being pinned here, and the second is the one that bites.

PARSING. The fragment below is carried in the test, not read from the real
file. The real one lives in another repo, is edited by hand, and would turn
these red for reasons that have nothing to do with this code.

MATCHING. On (ticker, sell date) ONLY. Not the account, not the share
count -- see the EOSE case, where both differ and the row is still the
right one.

And the gates: this path either produces every figure it promised or it
produces none. Degrading quietly is the failure this repo keeps meeting --
"16 rows filled" and "10 rows filled" read identically in the output, and
nobody counts.
"""

import pytest

from closed_positions import (
    ClosedPositionsUnusable,
    index_closed_positions,
    parse_closed_positions,
    read_closed_positions,
)


# Header names copied from the real Closed Positions table, not invented.
# The first version of this fragment made up "Sell Date"; the real column is
# "Closed Date", and "账户" is what the shared parser aliases to "Account".
# Every test passed against the invented names and the first real run found
# no table at all.
#
# The two quirks that genuinely appear in the file are kept: a "~" marking a
# reconstructed figure, and a "$" on every amount with the sign outside it.
FRAGMENT = """
# Closed Positions

| Ticker | 账户 | 轮次 | 类型 | Shares | Entry | Exit | Avg Cost | Avg Exit | P&L $ | P&L % | Reason | Closed Date |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| EOSE | Both Roth | 1 | 成长 | 170 | 2026-01-02 | 2026-03-11 | $7.95 | $12.40 | $756.50 | 56% | 目标达成 | 2026-03-11 |
| WOLF | Roth IRA | 1 | 成长 | 40 | 2026-01-05 | 2026-02-02 | ~$21.30 | $18.00 | -$132.00 | -15% | 止损 | 2026-02-02 |
| OKLO | ETRADE | 1 | 成长 | 25 | 2026-02-10 | 2026-05-19 | $61.00 | $88.20 | $680.00 | 44% | 目标达成 | 2026-05-19 |
"""


class TestParse:
    def test_reads_a_row(self):
        rows = parse_closed_positions(FRAGMENT)
        assert len(rows) == 3
        first = rows[0]
        assert first.ticker == "EOSE"
        assert first.account == "Both Roth"
        assert first.shares == pytest.approx(170)
        assert first.avg_cost == pytest.approx(7.95)
        assert first.sell_date.isoformat() == "2026-03-11"

    def test_a_tilde_marks_an_approximation_and_is_not_part_of_the_number(self):
        # "~$21.30" is how the file marks a figure the owner reconstructed.
        # Parsed naively it becomes a string, and a string that looks like a
        # number is exactly the kind of value that survives all the way to a
        # database column.
        wolf = [r for r in parse_closed_positions(FRAGMENT) if r.ticker == "WOLF"][0]
        assert wolf.avg_cost == pytest.approx(21.30)

    def test_an_explicit_plus_sign_is_not_part_of_the_number(self):
        # The real file writes gains as "+$3". Found by running against it;
        # the invented fragment had no such row, so nothing caught it and
        # the failure was a bare ValueError from inside the parser.
        md = FRAGMENT.replace("| $680.00 |", "| +$680 |")
        oklo = [r for r in parse_closed_positions(md) if r.ticker == "OKLO"][0]
        assert oklo.pnl == pytest.approx(680.0)

    def test_an_unreadable_cell_names_the_row_instead_of_raising_a_bare_error(self):
        md = FRAGMENT.replace("| $61.00 |", "| n/a |")
        with pytest.raises(ClosedPositionsUnusable, match="OKLO"):
            parse_closed_positions(md)

    def test_a_negative_amount_keeps_its_sign(self):
        wolf = [r for r in parse_closed_positions(FRAGMENT) if r.ticker == "WOLF"][0]
        assert wolf.pnl == pytest.approx(-132.00)


class TestRefusesUnusableCells:
    def test_a_blank_cost_is_refused_rather_than_read_as_zero(self):
        # _parse_money returns 0.0 for an empty cell, and 0.0 is a
        # syntactically fine cost basis: it flows into the column, gets
        # multiplied by the share count, and produces a realized gain equal
        # to the entire proceeds. Twelve lots in this database already carry
        # avg_cost = 0 for exactly this kind of reason, which is half of why
        # this change exists.
        md = FRAGMENT.replace("| $7.95 |", "|  |")
        with pytest.raises(ClosedPositionsUnusable, match="EOSE"):
            parse_closed_positions(md)

    def test_two_rows_for_the_same_ticker_and_date_are_refused(self):
        # The match index is a dict, so a second row for the same key
        # silently replaces the first and one cost basis is used where two
        # were meant. Nothing downstream can tell -- the count still comes
        # out right.
        dupe = FRAGMENT + (
            "| EOSE | ETRADE | 2 | 成长 | 70 | 2026-01-02 | 2026-03-11 | $9.10 | "
            "$12.40 | $231.00 | 36% | 目标达成 | 2026-03-11 |"
        )
        with pytest.raises(ClosedPositionsUnusable, match="more than once"):
            index_closed_positions(parse_closed_positions(dupe))


class TestGates:
    def test_a_missing_file_is_refused(self, tmp_path):
        with pytest.raises(ClosedPositionsUnusable, match="not found"):
            read_closed_positions(tmp_path / "nope.md")

    def test_a_row_count_that_does_not_match_expectation_is_refused(self):
        with pytest.raises(ClosedPositionsUnusable, match="3 rows"):
            parse_closed_positions(FRAGMENT, expected_rows=99)

