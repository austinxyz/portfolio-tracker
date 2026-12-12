"""Chase's realised gain-and-loss export: csv, 36 columns, one row per lot.

The sample's header is the real file's header, verbatim, all 36 of them. The
last parser written in this repository was built against a header invented
from the requirement -- eight tests, two evaluator rounds and five mutation
probes were all green, because they shared the invention with the code, and
the first real run said "no table found".

What this file holds down is the split. Four lots leave on the same day and
they are not all one term, so a reader that took the sale date alone, or
took the broker's own column, would still produce four plausible rows.
"""

from datetime import date

import pytest

from broker_readers import BrokerGLUnusable, chase, term_mismatches


class TestChaseFillsTheContract:
    def test_rows_carry_the_acquired_date(self, chase_csv):
        rows = chase.read(chase_csv)
        assert len(rows) == 4
        assert {r.acquired_date for r in rows} == {
            date(2024, 7, 25),
            date(2025, 1, 16),
            date(2025, 7, 23),
            date(2026, 1, 15),
        }

    def test_one_sale_splits_into_both_terms(self, chase_csv):
        # All four leave on 2026-05-14. Two were held past the anniversary
        # and two were not, so "one sale, one term" is wrong here -- and it
        # is wrong invisibly, because four rows still come back either way.
        rows = chase.read(chase_csv)
        assert {r.sell_date for r in rows} == {date(2026, 5, 14)}
        by_term = {}
        for row in rows:
            by_term.setdefault(row.term, []).append(row.acquired_date)
        assert sorted(by_term["long"]) == [date(2024, 7, 25), date(2025, 1, 16)]
        assert sorted(by_term["short"]) == [date(2025, 7, 23), date(2026, 1, 15)]

    def test_the_cost_comes_from_the_dollar_column_not_the_rounded_one(
        self, chase_csv
    ):
        # `Unit Cost Basis` is a DISPLAY column: the dollar figure divided by
        # the quantity and rounded to two decimals. `Cost Basis USD` is the
        # authoritative one.
        #
        # Found by parsing the real file and comparing against the figures in
        # the requirements, which were computed from the dollar column: three
        # of the four sales disagreed in the fourth decimal. On the real MCHI
        # sale the gap is 0.0019 per share -- eighteen cents on the lot, from
        # a per-share number that looks entirely ordinary.
        rows = chase.read(chase_csv)
        oldest = next(r for r in rows if r.acquired_date == date(2024, 7, 25))
        assert oldest.cost_per_share == pytest.approx(18.06 / 0.2007)
        assert oldest.cost_per_share != pytest.approx(89.99, abs=1e-9)


class TestAnUnusableCostEndsTheFile:
    """Chase refuses the whole export; Fidelity counts and carries on.

    That difference is deliberate -- four disposals whose basis the broker
    certainly knows, against nine zero-basis lots out of sixty-five in a Roth
    -- and until now only Fidelity's half had a test. An untested policy is
    indistinguishable from an accident, and the accident here would be
    importing three of the four sales and reporting success.
    """

    @pytest.mark.parametrize("cost", ["$0.00", "0", "", "-$12.00"])
    def test_a_cost_that_is_not_a_cost_takes_the_file_with_it(
        self, write_chase_csv, chase_row, cost
    ):
        path = write_chase_csv(rows=[
            chase_row(ticker="DIS", quantity="10", acquired="01/15/2026",
                      sold="05/14/2026", lot_total=cost, short="-2.20",
                      long="0"),
        ])
        with pytest.raises(BrokerGLUnusable):
            chase.read(path)

    def test_the_good_row_beside_it_does_not_come_back_either(
        self, write_chase_csv, chase_row
    ):
        # The assertion that "abort" means abort. Returning the readable rows
        # and raising afterwards would satisfy the test above and still hand
        # a partial import to a caller that has no way to tell.
        path = write_chase_csv(rows=[
            chase_row(ticker="DIS", quantity="10", acquired="01/15/2026",
                      sold="05/14/2026", lot_total="30.52", short="-2.20",
                      long="0"),
            chase_row(ticker="MCHI", quantity="50", acquired="01/15/2026",
                      sold="05/22/2026", lot_total="$0.00", short="-1.00",
                      long="0"),
        ])
        with pytest.raises(BrokerGLUnusable) as exc:
            chase.read(path)
        assert "MCHI" in str(exc.value)


class TestTheBrokersOwnTermIsCompared:
    """Chase's split agreed with the dates on all thirteen real lots checked.

    That is the reason it is worth comparing and the reason the comparison
    cannot be tested on the real shape alone: agreement proves nothing about
    which side wins. So there is a disagreeing lot below, constructed.
    """

    def test_no_mismatch_when_the_broker_agrees(self, chase_csv):
        assert term_mismatches(chase.read(chase_csv)) == []

    def test_a_disagreement_is_reported(self, write_chase_csv, chase_row):
        # Held 119 days and put in the long column -- Fidelity's failure
        # shape, transplanted onto Chase, because Chase never exhibits it.
        path = write_chase_csv(rows=[
            chase_row(ticker="DIS", quantity="0.2678", acquired="01/15/2026",
                      sold="05/14/2026", lot_total="30.52", short="0",
                      long="-2.20"),
        ])
        notes = term_mismatches(chase.read(path))
        assert len(notes) == 1
        # The note has to carry enough to find the lot in the export.
        assert "DIS" in notes[0]
        assert "2026-01-15" in notes[0]

    def test_the_derived_term_wins(self, write_chase_csv, chase_row):
        # The point of the whole arrangement: reporting the disagreement and
        # then deferring to the broker would be indistinguishable from this
        # in the notes, and wrong in the data.
        path = write_chase_csv(rows=[
            chase_row(ticker="DIS", quantity="0.2678", acquired="01/15/2026",
                      sold="05/14/2026", lot_total="30.52", short="0",
                      long="-2.20"),
        ])
        (row,) = chase.read(path)
        assert row.broker_term == "long"
        assert row.term == "short"

    def test_a_lot_that_realised_nothing_is_not_a_disagreement(
        self, write_chase_csv, chase_row
    ):
        # Both columns zero is the broker saying nothing, not the broker
        # saying "short". Treating it as a claim would bury the real
        # disagreements under a note per break-even lot.
        path = write_chase_csv(rows=[
            chase_row(ticker="DIS", quantity="1", acquired="01/15/2026",
                      sold="05/14/2026", lot_total="30.52", short="0",
                      long="0"),
        ])
        (row,) = chase.read(path)
        assert row.broker_term is None
        assert term_mismatches([row]) == []
