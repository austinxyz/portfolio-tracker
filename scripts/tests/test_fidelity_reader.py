"""Fidelity's closed-lots export: csv, 9 columns, one row per lot.

This export is in the change for what it disproves, not for its data. The
Roth it describes is tax-free, the taxable card excludes it entirely, and
nothing on screen moves. What it settles is that a broker's term column can
be uniformly wrong while looking entirely ordinary: all 65 real lots are
reported long, 59 of them were held under a year, one of them for six days.

The sample's header is the real file's, verbatim, `Symbol(CUSIP)` merged
column and all.
"""

from datetime import date

from broker_readers import fidelity, term_mismatches


class TestTheTermColumnIsNotBelieved:
    def test_a_six_day_hold_is_short_despite_the_long_column(self, fidelity_csv):
        # Every row of the sample says long, exactly as the real export does.
        # This is the assertion the whole reader exists for: agreeing with
        # that column would misreport fifty-nine real disposals.
        rows = fidelity.read(fidelity_csv)
        held_six_days = next(r for r in rows if r.ticker == "EOSE")
        assert held_six_days.acquired_date == date(2026, 6, 17)
        assert held_six_days.sell_date == date(2026, 6, 23)
        assert held_six_days.term == "short"
        assert held_six_days.broker_term == "long"

    def test_a_genuinely_long_lot_still_reads_long(self, fidelity_csv):
        # The control. Without it, a reader that answered "short" for
        # everything would pass the assertion above.
        held_over_a_year = next(
            r for r in fidelity.read(fidelity_csv) if r.ticker == "GLW"
        )
        assert held_over_a_year.term == "long"

    def test_the_disagreement_is_reported(self, fidelity_csv):
        notes = term_mismatches(fidelity.read(fidelity_csv))
        assert len(notes) == 1
        assert "EOSE" in notes[0]


class TestCostIsPerShare:
    def test_the_lot_total_is_divided_by_the_quantity(self, fidelity_csv):
        # `Cost basis` is the whole lot here; Chase publishes a per-share
        # column and this file does not. Passing the total through as the
        # per-share cost overstates basis by the share count -- a hundredfold
        # for this 100-share lot -- and still produces a plausible number.
        rows = fidelity.read(fidelity_csv)
        eose = next(r for r in rows if r.ticker == "EOSE")
        assert eose.quantity == 100
        assert eose.cost_per_share == 7.9499


class TestTheWrittenZeroCost:
    def test_the_zero_cost_row_does_not_come_back(self, fidelity_csv):
        # `$0.00` written into the cell, not a blank. The existing guard
        # checks for blanks only, and nine real rows walk past it and report
        # their entire proceeds as gain.
        rows, _ = fidelity.read_with_refusals(fidelity_csv)
        assert [r.ticker for r in rows] == ["EOSE", "GLW"]

    def test_the_zero_cost_row_is_counted_and_named(self, fidelity_csv):
        # Counted, not merely dropped. Silently excluding nine of sixty-five
        # rows and silently believing them are the same thing from the
        # outside: a report that does not mention them either way.
        _, refused = fidelity.read_with_refusals(fidelity_csv)
        assert len(refused) == 1
        assert "FXAIX" in refused[0]

    def test_the_registry_entry_drops_the_refused_rows_too(self, fidelity_csv):
        # `read` is what the registry calls, and it must not quietly reinstate
        # what `read_with_refusals` refused.
        assert [r.ticker for r in fidelity.read(fidelity_csv)] == ["EOSE", "GLW"]
