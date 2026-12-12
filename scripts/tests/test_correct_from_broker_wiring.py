"""The three arguments the second broker made necessary, and what they hold.

`--format` picks a reader; `--broker` records whose figure it was;
`--expected-total` is the assertion that catches the failure `--expected-rows`
cannot see.

THE TWO ASSERTIONS ARE NOT INTERCHANGEABLE, and that is the reason both
exist. A row count catches the export CHANGING SHAPE. A total catches the
parser READING THE WRONG COLUMN -- which is the failure the E*TRADE import
actually risked: every wrong-column reading available there overstated the
gain, produced a perfectly ordinary positive number, and left the row count
untouched. One test below deliberately proves the row count passes on input
the total rejects; without it, someone reasonably concludes one argument is
redundant.
"""

import subprocess
import sys
from datetime import date
from pathlib import Path

import pytest
from sqlmodel import Session, SQLModel, create_engine, select

from app.models import Account, Lot, TaxType, Trade, TradeAction

import correct_cost_basis_from_broker as mod
from broker_readers import GainLossRow

USER = "user-under-test"
ACCOUNT = "Chase"


@pytest.fixture()
def session():
    engine = create_engine("sqlite://")
    SQLModel.metadata.create_all(engine)
    with Session(engine) as s:
        yield s


@pytest.fixture()
def mchi(session):
    acct = Account(user_id=USER, name=ACCOUNT, tax_type=TaxType.taxable)
    session.add(acct)
    session.commit()
    session.refresh(acct)
    lot = Lot(user_id=USER, account_id=acct.id, ticker="MCHI",
              opening_shares=50, opening_cost_per_share=70.0,
              opening_date=date(2026, 1, 1), current_shares=0, avg_cost=70.0, avg_cost_source="markdown")
    session.add(lot)
    session.commit()
    session.refresh(lot)
    return lot


def _sell(session, lot, shares=50, price=55.52, day="2026-05-22",
          cost=None, source=None):
    t = Trade(lot_id=lot.id, action=TradeAction.sell, shares=shares, price=price,
              trade_date=date.fromisoformat(day),
              cost_basis_per_share=cost, cost_basis_source=source)
    session.add(t)
    session.commit()
    session.refresh(t)
    return t


def _gl(ticker="MCHI", qty=50, day="2026-05-22", cost=79.0796,
        acquired="2025-06-01", broker_term=None, proceeds=2776.0):
    return GainLossRow.build(
        ticker=ticker, quantity=qty,
        acquired_date=date.fromisoformat(acquired),
        sell_date=date.fromisoformat(day), cost_per_share=cost,
        broker_term=broker_term, proceeds=proceeds,
    )


# 50 x 79.0796 = 3953.98 of cost against 2776.00 of proceeds.
REALIZED = 2776.0 - 50 * 79.0796


class TestTheProvenanceIsWrittenWithTheFigure:
    def test_the_broker_is_recorded_beside_the_source(self, session, mchi):
        sale = _sell(session, mchi)
        mod.correct_from_broker(session, user_id=USER, account_name=ACCOUNT,
                                rows=[_gl()], broker="chase", write=True,
                                out=lambda _: None)
        session.refresh(sale)
        assert sale.cost_basis_source == "broker_gl"
        assert sale.cost_basis_broker == "chase"

    def test_no_term_split_is_written_as_null_not_zero(self, session, mchi):
        # The broker gave no split. 0 would claim it reported nothing
        # short-term on a disposal it classified, which is a different and
        # false statement -- and one that adds cleanly into any later sum.
        sale = _sell(session, mchi)
        mod.correct_from_broker(session, user_id=USER, account_name=ACCOUNT,
                                rows=[_gl()], broker="chase", write=True,
                                out=lambda _: None)
        session.refresh(sale)
        assert sale.realized_short_term_broker is None
        assert sale.realized_long_term_broker is None


class TestTheTotalAssertion:
    """The figure compared is REALISED P&L, on the broker's own terms.

    That is the number printed on the statement and the number the runbook
    tells the owner to copy (-2534.80 for the Chase run). Comparing a cost
    total instead would be defensible in isolation -- cost is all this
    importer writes -- and would abort every run made by following the
    documented command, which is the worst moment to discover a mismatch in
    definitions.
    """

    def test_a_mismatched_total_aborts_and_writes_nothing(self, session, mchi):
        sale = _sell(session, mchi)
        with pytest.raises(mod.BrokerGLUnusable):
            mod.assert_expected_total([_gl()], expected_total=-999.99)
        session.refresh(sale)
        assert sale.cost_basis_per_share is None

    def test_a_matching_total_passes(self, session, mchi):
        mod.assert_expected_total([_gl()], expected_total=REALIZED)

    def test_the_cost_total_is_not_what_is_compared(self):
        # The control that pins the definition. Without it, an
        # implementation summing cost passes every other case here by
        # simply having the tests hand it cost figures.
        with pytest.raises(mod.BrokerGLUnusable):
            mod.assert_expected_total([_gl()], expected_total=50 * 79.0796)

    def test_a_penny_of_float_drift_is_tolerated(self):
        # The exports carry two decimals and the sum of thirty-five rows
        # drifts far below a cent; a wrong column is off by orders of
        # magnitude. abs_tol=0.01, rel_tol=0 -- a relative tolerance would
        # scale with the total and quietly widen on a large import.
        mod.assert_expected_total([_gl()], expected_total=REALIZED + 0.009)

    def test_two_pennies_is_not(self):
        with pytest.raises(mod.BrokerGLUnusable):
            mod.assert_expected_total([_gl()], expected_total=REALIZED + 0.02)


class TestTheTwoAssertionsCatchDifferentThings:
    """The row count passes on exactly the input the total rejects.

    This is the whole argument for having both. Delete it and the next
    person to read the code concludes one is redundant -- correctly, as far
    as anything else here shows.
    """

    def test_the_row_count_does_not_notice_a_wrong_column(self):
        # Same number of rows, the cost read from the wrong column: a lot
        # total where a per-share figure belonged. Row count: fine.
        wrong_column = [_gl(cost=79.0796 * 50)]
        mod.assert_expected_rows(wrong_column, expected_rows=1)  # passes

    def test_the_total_does_notice(self):
        wrong_column = [_gl(cost=79.0796 * 50)]
        with pytest.raises(mod.BrokerGLUnusable):
            mod.assert_expected_total(wrong_column, expected_total=REALIZED)


class TestTheShareCountsAreShownSideBySide:
    def test_the_report_names_both_share_counts_when_they_differ(
        self, session, mchi
    ):
        # DIS is the real case: Chase reports 40.9551 shares against this
        # ledger's 40.6873, because the ledger is missing a buy. The
        # weighted cost per share is still right (it is a unit price), but
        # anything multiplied by shares is not, so the two numbers go in
        # the report side by side rather than being reconciled silently.
        _sell(session, mchi, shares=40.6873)
        lines: list[str] = []
        mod.correct_from_broker(
            session, user_id=USER, account_name=ACCOUNT,
            rows=[_gl(qty=40.9551)], broker="chase", out=lines.append,
        )
        report = "\n".join(lines)
        assert "40.9551" in report
        assert "40.6873" in report

    def test_matching_share_counts_produce_no_such_line(self, session, mchi):
        # Otherwise every ordinary row gets a discrepancy note and the one
        # that matters is lost in them.
        _sell(session, mchi, shares=50)
        lines: list[str] = []
        mod.correct_from_broker(
            session, user_id=USER, account_name=ACCOUNT,
            rows=[_gl(qty=50)], broker="chase", out=lines.append,
        )
        assert "share count" not in "\n".join(lines).lower()


class TestTheFormatArgument:
    def test_every_registered_reader_is_selectable(self):
        from broker_readers import READERS

        choices = mod.build_parser()._option_string_actions["--format"].choices
        assert set(choices) == set(READERS)

    def test_the_documented_chase_invocation_actually_runs(self):
        # A subprocess, not an in-process call: scripts/ tests get sys.path
        # fixed up by conftest, so an import that only works under pytest
        # looks identical to one that works. The last contract in this repo
        # that promised an invocation had 28 green tests and could not be
        # run at all.
        repo = Path(__file__).resolve().parents[2]
        result = subprocess.run(
            [sys.executable,
             str(repo / "scripts" / "correct_cost_basis_from_broker.py"),
             "--format", "chase", "--help"],
            cwd=repo / "backend", capture_output=True, text=True,
        )
        assert result.returncode == 0, result.stderr
        assert "--expected-total" in result.stdout
        assert "--broker" in result.stdout
