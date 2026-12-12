"""Holding period, and the cost guard that sits beside it.

WHY THESE CASES AND NOT OTHERS. Three real broker exports were parsed while
designing this, and NONE of them can tell the calendar rule apart from a day
count: Chase's nearest boundary is 295 days and its next is 483, both a
comfortable distance from the line. So every case here is constructed, and
the leap-year one carries the whole distinction:

    acquired 2024-01-01, sold 2025-01-01
        day count   366 > 365   -> long
        calendar    not past the anniversary -> SHORT  (correct)

2024 is a leap year, so a full year is 366 days. Without that case the two
rules agree on everything this repository has ever seen, and the wrong one
would ship with no symptom.

The zero-cost cases exist because Fidelity's export carries nine lots whose
cost is a literal `$0.00` rather than a blank, and the existing guard checks
for blanks. A zero basis reports the entire proceeds as gain and looks
completely ordinary doing it.
"""

from datetime import date

import pytest

from broker_readers import GainLossRow, classify_term


class TestTheAnniversaryRule:
    def test_a_year_spanning_a_leap_day_is_still_short(self):
        # THE case. A day count says long here; the calendar says short, and
        # the calendar is right — one year has not been exceeded.
        assert classify_term(date(2024, 1, 1), date(2025, 1, 1)) == "short"

    def test_the_day_after_the_anniversary_is_long(self):
        assert classify_term(date(2024, 1, 1), date(2025, 1, 2)) == "long"

    def test_exactly_one_year_is_short(self):
        # Held for a year is not held for MORE than a year.
        assert classify_term(date(2025, 3, 1), date(2026, 3, 1)) == "short"

    def test_a_non_leap_year_boundary_agrees_with_the_day_count(self):
        # Included so the leap case is visibly the exception rather than the
        # rule — if this one ever disagrees, the implementation is wrong in
        # a different way.
        assert classify_term(date(2025, 1, 1), date(2026, 1, 1)) == "short"
        assert classify_term(date(2025, 1, 1), date(2026, 1, 2)) == "long"

    def test_same_day_sale_is_short(self):
        assert classify_term(date(2026, 5, 1), date(2026, 5, 1)) == "short"

    def test_years_later_is_long(self):
        assert classify_term(date(2020, 4, 30), date(2026, 5, 14)) == "long"


class TestFebruary29:
    """A lot acquired on a leap day has no anniversary in a common year.

    The implementation places it on March 1. That is a CHOICE, not a fact —
    February 28 is equally defensible — and no real data has ever exercised
    it. These cases exist so the choice is written down somewhere that
    fails when someone changes it.
    """

    def test_february_28_of_the_following_year_is_still_short(self):
        assert classify_term(date(2024, 2, 29), date(2025, 2, 28)) == "short"

    def test_march_1_of_the_following_year_is_still_short(self):
        # The anniversary itself. Not past it.
        assert classify_term(date(2024, 2, 29), date(2025, 3, 1)) == "short"

    def test_march_2_of_the_following_year_is_long(self):
        assert classify_term(date(2024, 2, 29), date(2025, 3, 2)) == "long"


class TestZeroCostIsNotACost:
    """A literal zero must not pass as a cost basis.

    `scripts/broker_gl.py` guards against a BLANK cell, with a comment
    saying a blank reads as 0.00 and reports the whole proceeds as gain.
    Nine rows in Fidelity's export are an explicit `$0.00`, which sails
    straight through that guard and does exactly what it warned about.
    """

    @pytest.mark.parametrize(
        "raw",
        [
            0, 0.0, "0", "0.00", "$0.00",
            # Signs appear on both sides of the symbol in these files.
            "-$0.00", "+$0", "$-0.00",
            # Blank forms.
            "", "  ", None, "--",
            # NOT decoration: float("nan") <= 0 is False, so a naive
            # positivity check lets it through, and it then propagates
            # through every sum that touches it.
            "nan", "NaN", float("nan"), "inf", "-inf", float("inf"),
        ],
    )
    def test_rejected_at_construction(self, raw):
        with pytest.raises(ValueError):
            GainLossRow.build(
                ticker="FXAIX",
                quantity=0.116,
                acquired_date=date(2024, 12, 20),
                sell_date=date(2026, 4, 17),
                cost_per_share=raw,
            )

    def test_zero_and_blank_take_the_same_path(self):
        # Same exception type and both say what the problem is, so a caller
        # counting them cannot end up counting only one kind.
        errors = []
        for raw in ("$0.00", ""):
            with pytest.raises(ValueError) as exc:
                GainLossRow.build(
                    ticker="X", quantity=1.0,
                    acquired_date=date(2025, 1, 1), sell_date=date(2026, 6, 1),
                    cost_per_share=raw,
                )
            errors.append(str(exc.value))
        assert all("cost" in e.lower() for e in errors), errors

    def test_a_real_cost_is_accepted_and_classified(self):
        row = GainLossRow.build(
            ticker="DIS", quantity=5.0,
            acquired_date=date(2020, 4, 30), sell_date=date(2026, 5, 14),
            cost_per_share="$108.72",
        )
        assert row.cost_per_share == pytest.approx(108.72)
        assert row.term == "long"

    def test_a_negative_cost_is_also_refused(self):
        with pytest.raises(ValueError):
            GainLossRow.build(
                ticker="X", quantity=1.0,
                acquired_date=date(2025, 1, 1), sell_date=date(2026, 6, 1),
                cost_per_share=-5.0,
            )


class TestQuantityIsGuardedToo:
    """The same guard, on the other number, with its own cases.

    Every case above hardcodes a valid quantity, so the shares half of the
    guard had no test behind it at all — the exact shape of "an assertion
    that names a behaviour it does not constrain". A reader handing over a
    pandas NaN would sail through and poison the same sums, for the same
    reason: `float("nan") <= 0` is False.
    """

    @pytest.mark.parametrize(
        "quantity",
        [0, 0.0, -1.0, float("nan"), float("inf"), float("-inf")],
    )
    def test_refused(self, quantity):
        with pytest.raises(ValueError):
            GainLossRow.build(
                ticker="X", quantity=quantity,
                acquired_date=date(2025, 1, 1), sell_date=date(2026, 6, 1),
                cost_per_share=10.0,
            )

    def test_a_fractional_quantity_is_fine(self):
        # Fractional shares are ordinary here -- Chase sold 0.6074 of ARKG.
        row = GainLossRow.build(
            ticker="ARKG", quantity=0.6074,
            acquired_date=date(2021, 12, 31), sell_date=date(2026, 4, 14),
            cost_per_share=62.961,
        )
        assert row.quantity == pytest.approx(0.6074)


class TestSellBeforeAcquire:
    def test_refused(self):
        # Not pedantry: a swapped column pair in a new reader produces
        # exactly this, and it would otherwise classify as short-term and
        # look unremarkable.
        with pytest.raises(ValueError):
            GainLossRow.build(
                ticker="X", quantity=1.0,
                acquired_date=date(2026, 6, 1), sell_date=date(2025, 1, 1),
                cost_per_share=10.0,
            )
