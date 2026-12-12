"""The three readers must answer the same way to the same condition.

Not a style point. The readers differ on purpose about columns, dates and
what a refusal costs, and every one of those differences is written down.
An UNWRITTEN difference is the dangerous kind: it is discovered by one
export behaving unlike the other two on a row nobody thought about.

A nameless row is the case here. Two readers used to skip it silently and
one used to build a row with an empty ticker -- and a silently skipped row
is the worst of the three answers, because the import then reports a count
that is right about what it did and wrong about what was in the file.
"""

import pytest

from broker_readers import BrokerGLUnusable, GainLossRow, chase, etrade, fidelity
from conftest import ETRADE_HEADERS


class TestANamelessRowIsNeverSilentlyDropped:
    def test_the_contract_refuses_it(self):
        # The guard belongs at the single construction point, like the cost
        # guard beside it. Written once per reader, it grows on one copy.
        from datetime import date

        with pytest.raises(ValueError, match="ticker"):
            GainLossRow.build(
                ticker="   ",
                quantity=1,
                acquired_date=date(2025, 1, 1),
                sell_date=date(2026, 1, 1),
                cost_per_share=10.0,
            )

    def test_chase_refuses_the_file(self, write_chase_csv, chase_row):
        path = write_chase_csv(rows=[
            chase_row(ticker="", quantity="1", acquired="01/15/2026",
                      sold="05/14/2026", lot_total="30.52", short="0",
                      long="-2.20"),
        ])
        with pytest.raises(BrokerGLUnusable):
            chase.read(path)

    def test_etrade_refuses_the_file(self, tmp_path):
        import openpyxl

        wb = openpyxl.Workbook()
        wb.active.append(ETRADE_HEADERS)
        wb.active.append(
            ["Sell", "", "RS", 10, "12/15/2024", 0, 63.84, "03/02/2026",
             894.2, 89.42, 0, "Long"]
        )
        path = tmp_path / "G&L_Expanded.xlsx"
        wb.save(path)
        with pytest.raises(BrokerGLUnusable):
            etrade.read(path)

    def test_fidelity_counts_it_rather_than_dropping_it(self, write_fidelity_csv):
        # Fidelity refuses per row instead of per file -- that difference is
        # deliberate and documented (nine bad rows out of sixty-five). What
        # must not differ is that the row is ACCOUNTED FOR either way.
        path = write_fidelity_csv(rows=[
            ["(29415C101)", "EOS ENERGY ENTERPRISES INC COM CL A", "2026-06-17",
             "2026-06-23", "100", "$794.99", "$645.99", " --", " -$149.00"],
        ])
        rows, refused = fidelity.read_with_refusals(path)
        assert rows == []
        assert len(refused) == 1
