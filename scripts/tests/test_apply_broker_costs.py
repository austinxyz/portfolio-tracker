"""Writing the reconciliation sheet's figures into lots.avg_cost.

On 2026-08-17 this was done by hand: SQL generated from the sheet, pasted
into the Supabase editor, the file thrown away. The brokers' figures move a
few times a year, so it will be done again -- and the hand-run left no trace
in the database of which values had been checked.

Three of the assertions here exist because of specific failures this
repository has had:

  * dry-run has to walk the whole write path and roll back, not return
    early. A fake dry-run that adds nothing satisfies "the tables did not
    change" while hiding the unique-constraint conflicts that only surface
    on the real run.

  * a row whose value already matches still has to be written. That is what
    the first run looks like for thirty-two of the thirty-three lots: the
    value is right, the provenance is missing.

  * the total assertion has to be capable of failing. `realized-pnl` shipped
    an `--expected-total` that compared a different quantity than the one it
    was documented to compare, and every unit test passed because they all
    fed the implementation's own quantity back to it.
"""

import os
import sys
from datetime import date
from pathlib import Path

import pytest
from sqlmodel import Session, SQLModel, create_engine, select

from app.models import Account, Lot, TaxType

from apply_broker_costs import BrokerCostsRejected, apply_broker_costs

USER = "user-under-test"


@pytest.fixture()
def session():
    engine = create_engine("sqlite://")
    SQLModel.metadata.create_all(engine)
    with Session(engine) as s:
        yield s


@pytest.fixture()
def account(session):
    acct = Account(user_id=USER, name="E*TRADE", tax_type=TaxType.taxable)
    session.add(acct)
    session.commit()
    session.refresh(acct)
    return acct


def _lot(session, account, ticker="EBAY", shares=2622.0, avg_cost=48.3557,
         source="markdown", as_of=None):
    lot = Lot(user_id=USER, account_id=account.id, ticker=ticker,
              current_shares=shares, avg_cost=avg_cost,
              avg_cost_source=source, avg_cost_as_of=as_of)
    session.add(lot)
    session.commit()
    session.refresh(lot)
    return lot


def _sheet(costs, sources=None):
    """The three inputs a reconciliation sheet supplies, already parsed."""
    return {
        "costs": costs,
        "sources": sources or {k: "broker_sheet" for k in costs},
    }


class TestDryRunIsTheDefault:
    def test_nothing_is_written_without_write(self, session, account):
        _lot(session, account)
        sheet = _sheet({("EBAY", "E*TRADE"): 45.5937})

        apply_broker_costs(session, user_id=USER, costs=sheet["costs"],
                           sources=sheet["sources"], today=date(2026, 8, 17))

        lot = session.exec(select(Lot)).one()
        assert lot.avg_cost == pytest.approx(48.3557)
        assert lot.avg_cost_source == "markdown"

    def test_the_dry_run_had_something_pending_before_it_rolled_back(
        self, session, account
    ):
        # Counting rows afterwards is not enough: an implementation that
        # returns early, having added nothing, passes that check while
        # never exercising the write path at all. What separates them is
        # whether the session was actually dirty at rollback time.
        _lot(session, account)
        sheet = _sheet({("EBAY", "E*TRADE"): 45.5937})
        seen = {}

        def spy():
            seen["dirty"] = [
                (obj.ticker, obj.avg_cost) for obj in session.dirty
                if isinstance(obj, Lot)
            ]

        apply_broker_costs(session, user_id=USER, costs=sheet["costs"],
                           sources=sheet["sources"], today=date(2026, 8, 17),
                           before_rollback=spy)

        assert seen["dirty"] == [("EBAY", pytest.approx(45.5937))]


class TestWritingLandsAllThreeColumns:
    def test_value_source_and_date_arrive_together(self, session, account):
        _lot(session, account)

        apply_broker_costs(
            session, user_id=USER,
            costs={("EBAY", "E*TRADE"): 45.5937},
            sources={("EBAY", "E*TRADE"): "computed_holdings"},
            today=date(2026, 8, 17), write=True,
        )

        lot = session.exec(select(Lot)).one()
        assert lot.avg_cost == pytest.approx(45.5937)
        assert lot.avg_cost_source == "computed_holdings"
        assert lot.avg_cost_as_of == date(2026, 8, 17)

    def test_a_row_whose_value_already_matches_still_gets_its_provenance(
        self, session, account
    ):
        # Thirty-two of the thirty-three lots look exactly like this on the
        # first run: corrected by hand in August, so the value is already
        # right and only the label is missing. An implementation that skips
        # rows whose value would not change leaves all of them unlabelled,
        # and every assertion about the values still passes.
        _lot(session, account, avg_cost=599.92, ticker="VOO")

        apply_broker_costs(
            session, user_id=USER,
            costs={("VOO", "E*TRADE"): 599.92},
            sources={("VOO", "E*TRADE"): "broker_sheet"},
            today=date(2026, 8, 17), write=True,
        )

        lot = session.exec(select(Lot)).one()
        assert lot.avg_cost == pytest.approx(599.92)
        assert lot.avg_cost_source == "broker_sheet"
        assert lot.avg_cost_as_of == date(2026, 8, 17)


class TestARowMatchingNoLot:
    def test_it_is_reported_and_no_lot_is_created(self, session, account):
        # Creating one would produce a lot with a cost and no shares, keyed
        # to nothing anybody holds. Skipping it silently would hide the more
        # likely cause: an account name that stopped matching, which reads
        # exactly like a row nobody filled in.
        _lot(session, account)

        plan = apply_broker_costs(
            session, user_id=USER,
            costs={("EBAY", "E*TRADE"): 45.5937, ("NVDA", "Chase"): 100.0},
            sources={("EBAY", "E*TRADE"): "broker_sheet",
                     ("NVDA", "Chase"): "broker_sheet"},
            today=date(2026, 8, 17), write=True,
        )

        assert plan.unmatched == [("NVDA", "Chase")]
        assert len(session.exec(select(Lot)).all()) == 1


class TestTheTwoAssertions:
    """`--expected-rows` and `--expected-cost-delta` catch different failures.

    The row count catches a sheet that lost rows or account names that
    stopped matching. The cost delta catches the same number of rows with
    the wrong values moved -- a failure the row count cannot see.
    """

    def _two_lots(self, session, account):
        _lot(session, account, ticker="EBAY", shares=2622.0, avg_cost=48.3557)
        _lot(session, account, ticker="VOO", shares=33.05, avg_cost=599.92)

    def test_a_row_count_that_does_not_match_stops_the_run(self, session, account):
        self._two_lots(session, account)

        with pytest.raises(BrokerCostsRejected) as err:
            apply_broker_costs(
                session, user_id=USER,
                costs={("EBAY", "E*TRADE"): 45.5937},
                sources={("EBAY", "E*TRADE"): "broker_sheet"},
                today=date(2026, 8, 17), write=True, expected_rows=2,
            )

        assert "1" in str(err.value) and "2" in str(err.value)
        assert session.exec(
            select(Lot).where(Lot.ticker == "EBAY")
        ).one().avg_cost == pytest.approx(48.3557)

    def test_a_cost_delta_that_does_not_match_stops_the_run(self, session, account):
        self._two_lots(session, account)

        with pytest.raises(BrokerCostsRejected):
            apply_broker_costs(
                session, user_id=USER,
                costs={("EBAY", "E*TRADE"): 45.5937},
                sources={("EBAY", "E*TRADE"): "broker_sheet"},
                today=date(2026, 8, 17), write=True,
                expected_cost_delta=-100.0,
            )

        assert session.exec(
            select(Lot).where(Lot.ticker == "EBAY")
        ).one().avg_cost == pytest.approx(48.3557)

    def test_the_delta_is_shares_weighted_dollars(self, session, account):
        # A share count moving $2.7620 a share is that many times $2.7620
        # of cost basis -- the figure the caller computes independently and
        # passes in. A per-share delta would be -2.76 and would pass an
        # implementation that never multiplied by anything.
        self._two_lots(session, account)

        plan = apply_broker_costs(
            session, user_id=USER,
            costs={("EBAY", "E*TRADE"): 45.5937},
            sources={("EBAY", "E*TRADE"): "computed_holdings"},
            today=date(2026, 8, 17), write=True,
            expected_rows=1, expected_cost_delta=-7241.96,
        )

        assert plan.cost_delta == pytest.approx(-7241.96, abs=0.01)

    def test_a_row_count_passed_as_the_delta_is_refused(self, session, account):
        # The reverse control. Feed only the right quantity and any
        # implementation passes -- including one comparing the row count,
        # which is what `realized-pnl` shipped: --expected-total documented
        # as the P&L total, implemented against the cost total, every unit
        # test green because they all fed it its own quantity.
        self._two_lots(session, account)

        with pytest.raises(BrokerCostsRejected):
            apply_broker_costs(
                session, user_id=USER,
                costs={("EBAY", "E*TRADE"): 45.5937},
                sources={("EBAY", "E*TRADE"): "broker_sheet"},
                today=date(2026, 8, 17), write=True,
                expected_rows=1, expected_cost_delta=1.0,
            )


class TestTheReportComesBeforeTheWrite:
    def test_every_row_is_printed_before_anything_is_committed(
        self, session, account
    ):
        # Printed after the commit it would be a receipt, not a check. This
        # repository shipped exactly that once: account names and tax types
        # printed after session.commit(), so the first real run showed a
        # misclassification that was already in the database.
        _lot(session, account)
        log = []

        original_commit = session.commit

        def watched_commit():
            log.append(("commit", None))
            original_commit()

        session.commit = watched_commit
        apply_broker_costs(
            session, user_id=USER,
            costs={("EBAY", "E*TRADE"): 45.5937},
            sources={("EBAY", "E*TRADE"): "computed_holdings"},
            today=date(2026, 8, 17), write=True,
            out=lambda line: log.append(("print", line)),
        )
        session.commit = original_commit

        kinds = [kind for kind, _ in log]
        assert "commit" in kinds
        assert kinds.index("commit") == len(kinds) - 1
        body = "\n".join(line for kind, line in log if kind == "print")
        assert "EBAY" in body
        assert "48.3557" in body and "45.5937" in body
        assert "markdown" in body and "computed_holdings" in body


class TestItRunsTheWayItIsDocumented:
    def test_invoking_the_file_directly_from_backend_works(self, tmp_path):
        # Through subprocess and from backend/, because that is the only
        # shape that catches it: every test above imports the module through
        # a conftest that has already repaired sys.path. A script in this
        # repository shipped with 28 green tests and an invocation that
        # could not start.
        import subprocess

        sheet = tmp_path / "broker.csv"
        sheet.write_text(
            "ticker,account,broker_avg_cost,basis_source\n"
            "EBAY,E*TRADE,45.5937,computed_holdings\n",
            encoding="utf-8",
        )
        script = Path(__file__).resolve().parent.parent / "apply_broker_costs.py"

        proc = subprocess.run(
            [sys.executable, str(script), "--broker-costs", str(sheet),
             "--user-id", "nobody-at-all"],
            cwd=str(Path(__file__).resolve().parents[2] / "backend"),
            capture_output=True, text=True,
            env={**os.environ, "DATABASE_URL": "postgresql://x:y@127.0.0.1:1/none"},
        )

        # It cannot reach a database here, and that is the point: reaching
        # the connection failure means argument parsing, the sheet reader and
        # every import already worked.
        assert "No module named" not in proc.stderr
        assert "cannot connect to" in (proc.stdout + proc.stderr)
