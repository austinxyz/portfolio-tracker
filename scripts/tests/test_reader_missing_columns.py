"""A column gone means no rows at all, in every format.

The alternative is worse than it looks. A reader that skipped the rows it
could not read would return a shorter list, and a shorter list of correct
rows is indistinguishable in the output from a complete one: the import
reports "4 corrected" either way, and the count it prints is the only
evidence anyone sees.

One case per format, because the check lives in each reader's required-column
tuple and a shared assertion would pass while two of the three tuples were
empty.
"""

import pytest

from broker_readers import BrokerGLUnusable, chase, etrade, fidelity
from conftest import (
    CHASE_HEADERS,
    ETRADE_HEADERS,
    ETRADE_ROWS,
    FIDELITY_HEADERS,
)


def _without(headers, column):
    assert column in headers, f"{column} is not in the sample to begin with"
    return [h for h in headers if h != column]


class TestAMissingColumnRefusesTheWholeFile:
    def test_chase_without_the_cost_column(self, write_chase_csv):
        # `Cost Basis USD`, the authoritative dollar figure -- not the
        # rounded `Unit Cost Basis` display column, which this reader
        # deliberately does not touch.
        path = write_chase_csv(headers=_without(CHASE_HEADERS, "Cost Basis USD"))
        with pytest.raises(BrokerGLUnusable) as exc:
            chase.read(path)
        assert "Cost Basis USD" in str(exc.value)

    def test_chase_without_the_acquired_date(self, write_chase_csv):
        # Separate from the cost case: without it, the term of every lot
        # would have to be invented, and the export gives no signal that
        # anything was invented.
        path = write_chase_csv(headers=_without(CHASE_HEADERS, "Acquired Date"))
        with pytest.raises(BrokerGLUnusable):
            chase.read(path)

    def test_fidelity_without_the_cost_column(self, write_fidelity_csv):
        path = write_fidelity_csv(headers=_without(FIDELITY_HEADERS, "Cost basis"))
        with pytest.raises(BrokerGLUnusable) as exc:
            fidelity.read(path)
        assert "Cost basis" in str(exc.value)

    def test_fidelity_without_the_merged_symbol_column(self, write_fidelity_csv):
        path = write_fidelity_csv(headers=_without(FIDELITY_HEADERS, "Symbol(CUSIP)"))
        with pytest.raises(BrokerGLUnusable):
            fidelity.read(path)

    def test_etrade_without_the_adjusted_cost_column(self, tmp_path):
        import openpyxl

        wb = openpyxl.Workbook()
        wb.active.append(
            _without(ETRADE_HEADERS, "Adjusted Cost Basis Per Share")
        )
        for row in ETRADE_ROWS:
            wb.active.append(row[:6] + row[7:])
        path = tmp_path / "G&L_Expanded.xlsx"
        wb.save(path)
        with pytest.raises(BrokerGLUnusable) as exc:
            etrade.read(path)
        assert "Adjusted Cost Basis Per Share" in str(exc.value)


class TestARefusalReturnsNothing:
    """The refusals above must not be paired with a partial result.

    Asserting the raise alone would still pass a reader that had already
    handed rows to a caller before it noticed -- which is the shape that
    produces a half-written import.
    """

    def test_fidelity_refuses_before_producing_any_row(self, write_fidelity_csv):
        path = write_fidelity_csv(headers=_without(FIDELITY_HEADERS, "Cost basis"))
        with pytest.raises(BrokerGLUnusable):
            rows, refused = fidelity.read_with_refusals(path)
            assert rows == [] and refused == []
