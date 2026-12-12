"""The cost-basis reconciliation report.

Read-only, and its whole job is to be checked against a broker by a human
reading down the screen. That shapes what the tests pin.

The report exists because `lots.avg_cost` was copied verbatim out of
positions.md by migrate_from_markdown and is never touched again --
record_trade maintains it, but the imported trades were written as rows
rather than replayed through record_trade, so eight months of buys never
reached the average. VOO showed $478.30 against the broker's $599.92 and
overstated unrealised P&L by about $4,000, in a way nothing on any screen
could flag.

Two things here are easy to get wrong in a way that still reads as working:

  * a lot with no avg_cost must not report a cost of 0. Zero cost makes
    unrealised equal the entire market value, which is a claim, and it is
    the same `x or 0` collapse this repository has been bitten by before.

  * the report must name the database it read. A reconciliation printed
    against the local docker container looks exactly like one printed
    against production -- same columns, same plausible numbers -- and the
    only thing that separates them is the connection, which is precisely
    what the output otherwise never mentions.
"""

import subprocess
import sys
from unittest import mock
from pathlib import Path

import pytest
from sqlmodel import Session, SQLModel, create_engine

from app.models import Account, Lot, LotStatus, Price, TaxType, Trade, TradeAction

from reconcile_cost_basis import (
    BrokerCostsUnusable,
    LotReconciliation,
    read_broker_costs,
    read_broker_shares,
    read_broker_basis_sources,
    emit_template,
    explain_connection_failure,
    build_report,
    describe_database,
    format_report,
)

SCRIPTS_DIR = Path(__file__).resolve().parent.parent
BACKEND_DIR = SCRIPTS_DIR.parent / "backend"

USER = "owner"


@pytest.fixture
def session():
    engine = create_engine("sqlite://")
    SQLModel.metadata.create_all(engine)
    with Session(engine) as s:
        yield s


def _account(session, name="RH", tax=TaxType.taxable):
    a = Account(user_id=USER, name=name, tax_type=tax)
    session.add(a)
    session.commit()
    session.refresh(a)
    return a


def _lot(
    session,
    account,
    ticker="VOO",
    shares=33.05,
    avg_cost=478.30,
    status=LotStatus.active,
    **kw,
):
    lot = Lot(
        user_id=USER,
        account_id=account.id,
        ticker=ticker,
        current_shares=shares,
        avg_cost=avg_cost, avg_cost_source=None if avg_cost is None else "markdown",
        status=status,
        **kw,
    )
    session.add(lot)
    session.commit()
    session.refresh(lot)
    return lot


def _price(session, ticker, price, as_of="2026-08-14"):
    from datetime import date

    y, m, d = (int(p) for p in as_of.split("-"))
    session.add(Price(ticker=ticker, as_of_date=date(y, m, d), price=price))
    session.commit()


class TestTheFigures:
    def test_reports_cost_and_unrealised_for_a_priced_lot(self, session):
        acct = _account(session)
        _lot(session, acct)
        _price(session, "VOO", 713.61)

        rows = build_report(session, user_id=USER)

        assert len(rows) == 1
        row = rows[0]
        assert row.ticker == "VOO"
        assert row.account == "RH"
        assert row.avg_cost == pytest.approx(478.30)
        assert row.cost_basis == pytest.approx(33.05 * 478.30)
        assert row.market_value == pytest.approx(33.05 * 713.61)
        assert row.unrealized == pytest.approx(33.05 * 713.61 - 33.05 * 478.30)

    def test_states_what_one_dollar_of_cost_error_is_worth(self, session):
        # The reader is comparing avg_cost against a broker by eye. What
        # they need next is how much a discrepancy costs, and that is the
        # share count -- $1 wrong on VOO's 33.05 shares is $33.05 of
        # invented gain. Without it every row looks equally worth checking.
        acct = _account(session)
        _lot(session, acct, shares=33.05)
        _price(session, "VOO", 713.61)

        row = build_report(session, user_id=USER)[0]

        assert row.dollars_per_unit_of_cost == pytest.approx(33.05)


class TestNullIsNotZero:
    def test_a_lot_with_no_avg_cost_reports_no_cost_rather_than_zero(self, session):
        # cost_basis = shares * (avg_cost or 0) is what the application does,
        # which makes unrealised equal the whole market value. The report
        # must not repeat that: it says the cost is unknown.
        acct = _account(session)
        _lot(session, acct, ticker="KWEB", avg_cost=None)
        _price(session, "KWEB", 40.0)

        row = build_report(session, user_id=USER)[0]

        assert row.avg_cost is None
        assert row.cost_basis is None
        assert row.unrealized is None
        assert row.market_value == pytest.approx(33.05 * 40.0)

    def test_and_says_so_in_the_rendered_table(self, session):
        acct = _account(session)
        _lot(session, acct, ticker="KWEB", avg_cost=None)
        _price(session, "KWEB", 40.0)

        text = format_report(build_report(session, user_id=USER), "somewhere")
        row = [ln for ln in text.splitlines() if ln.startswith("KWEB")][0]

        # Two em dashes: the cost and the unrealised, both unknown. An
        # earlier version checked `"$0.00" not in text`, which no
        # implementation could violate -- the formatter prints no dollar
        # signs -- and a probe collapsing None to 0 left it green. The
        # replacement first tried `"0.00" not in row`, which fails on clean
        # code because the price cell reads 40.00. Count the dashes instead.
        assert row.count("—") >= 2
        assert "no cost recorded" in row

    def test_an_unquoted_lot_reports_no_market_value(self, session):
        acct = _account(session)
        _lot(session, acct, ticker="ILLQD", avg_cost=90.0)

        row = build_report(session, user_id=USER)[0]

        assert row.price is None
        assert row.market_value is None
        assert row.unrealized is None
        assert row.cost_basis == pytest.approx(33.05 * 90.0)


class TestShareReconciliation:
    def test_flags_shares_no_trade_accounts_for(self, session):
        # VOO in production: opening 21.9163 plus 11.1250 bought is 33.0413,
        # while the lot says 33.05. The 0.0087 difference has no trade
        # behind it. Small in dollars, but it is the same import path that
        # produced the wrong average, so the report surfaces it.
        acct = _account(session)
        lot = _lot(session, acct, shares=33.05, opening_shares=21.9163)
        session.add(
            Trade(
                user_id=USER,
                lot_id=lot.id,
                ticker="VOO",
                action=TradeAction.buy,
                shares=11.1250,
                price=653.28,
                trade_date=__import__("datetime").date(2026, 3, 1),
            )
        )
        session.commit()
        _price(session, "VOO", 713.61)

        row = build_report(session, user_id=USER)[0]

        assert row.shares_from_history == pytest.approx(33.0413)
        assert row.share_gap == pytest.approx(0.0087, abs=1e-6)

    def test_no_gap_when_the_history_adds_up(self, session):
        acct = _account(session)
        lot = _lot(session, acct, ticker="QQQ", shares=33.9, opening_shares=22.0052)
        session.add(
            Trade(
                user_id=USER,
                lot_id=lot.id,
                ticker="QQQ",
                action=TradeAction.buy,
                shares=11.8948,
                price=652.07,
                trade_date=__import__("datetime").date(2026, 3, 1),
            )
        )
        session.commit()

        row = build_report(session, user_id=USER)[0]

        assert row.share_gap == pytest.approx(0.0, abs=1e-9)

    def test_a_lot_with_no_history_at_all_is_not_called_a_disagreement(self, session):
        # No opening row and no trades. The naive subtraction makes the gap
        # equal the entire holding, which lights the warning on every such
        # lot and drowns the ones where a real history genuinely disagrees.
        # "Nothing was ever recorded" and "the record contradicts the
        # balance" are different findings and must not share a flag.
        acct = _account(session)
        _lot(session, acct, shares=33.05, opening_shares=0)

        row = build_report(session, user_id=USER)[0]

        assert row.has_history is False
        assert row.share_gap == pytest.approx(0.0, abs=1e-9)

    def test_a_lot_with_history_still_reports_one(self, session):
        acct = _account(session)
        _lot(session, acct, shares=33.05, opening_shares=21.9163)

        row = build_report(session, user_id=USER)[0]

        assert row.has_history is True

    def test_the_two_are_worded_differently(self, session):
        acct = _account(session)
        _lot(session, acct, ticker="AAAA", shares=10, opening_shares=0)
        _lot(session, acct, ticker="BBBB", shares=10, opening_shares=9)

        text = format_report(build_report(session, user_id=USER), "x")
        none_row = [ln for ln in text.splitlines() if ln.startswith("AAAA")][0]
        gap_row = [ln for ln in text.splitlines() if ln.startswith("BBBB")][0]

        assert "no history" in none_row
        assert "no trade explains" not in none_row
        assert "no trade explains" in gap_row

    def test_a_sale_reduces_the_share_history(self, session):
        # Without this the gap calculation could ignore sells entirely and
        # still pass every case above, since none of them has one.
        import datetime

        acct = _account(session)
        lot = _lot(session, acct, ticker="QQQ", shares=5.0, opening_shares=10.0)
        session.add(
            Trade(
                user_id=USER,
                lot_id=lot.id,
                ticker="QQQ",
                action=TradeAction.sell,
                shares=5.0,
                price=700.0,
                trade_date=datetime.date(2026, 3, 1),
            )
        )
        session.commit()

        row = build_report(session, user_id=USER)[0]

        assert row.shares_from_history == pytest.approx(5.0)
        assert row.share_gap == pytest.approx(0.0, abs=1e-9)


class TestScope:
    def test_closed_lots_are_left_out(self, session):
        acct = _account(session)
        _lot(session, acct, ticker="EBAY", shares=0, status=LotStatus.closed)
        _lot(session, acct, ticker="VOO")

        tickers = [r.ticker for r in build_report(session, user_id=USER)]

        assert tickers == ["VOO"]

    def test_another_user_is_not_reconciled(self, session):
        acct = _account(session)
        other = Account(user_id="someone-else", name="RH", tax_type=TaxType.taxable)
        session.add(other)
        session.commit()
        session.refresh(other)
        session.add(
            Lot(
                user_id="someone-else",
                account_id=other.id,
                ticker="AAPL",
                current_shares=10,
                avg_cost=100, avg_cost_source="markdown",
                status=LotStatus.active,
            )
        )
        _lot(session, acct)
        session.commit()

        tickers = [r.ticker for r in build_report(session, user_id=USER)]

        assert tickers == ["VOO"]

    def test_ordered_by_account_then_ticker(self, session):
        # The reader works one brokerage screen at a time.
        rh = _account(session, "RH")
        chase = _account(session, "Chase")
        _lot(session, rh, ticker="VOO")
        _lot(session, rh, ticker="QQQ")
        _lot(session, chase, ticker="AAPL")

        pairs = [(r.account, r.ticker) for r in build_report(session, user_id=USER)]

        assert pairs == [("Chase", "AAPL"), ("RH", "QQQ"), ("RH", "VOO")]


class TestItNamesTheDatabase:
    def test_describes_host_and_database(self):
        got = describe_database(
            "postgresql://someone:hunter2@db.abcdefgh.supabase.co:5432/postgres"
        )

        assert "db.abcdefgh.supabase.co" in got
        assert "postgres" in got

    def test_a_hostless_url_is_named_by_its_path_alone(self):
        # sqlite has no host. Rendering the missing one as "?" put a
        # question mark in front of the one line whose entire job is to
        # remove doubt about which database was read.
        got = describe_database("sqlite:////tmp/demo.db")

        assert not got.startswith("?")
        assert "demo.db" in got

    def test_never_prints_the_password(self):
        got = describe_database("postgresql://someone:hunter2@localhost:5432/stock")

        assert "hunter2" not in got

    def test_the_rendered_report_carries_it(self, session):
        # A reconciliation run against the local container looks exactly
        # like one run against production. This line is the only thing that
        # tells them apart, so it is part of the report, not a log line.
        acct = _account(session)
        _lot(session, acct)
        _price(session, "VOO", 713.61)

        text = format_report(build_report(session, user_id=USER), "db.xyz.supabase.co/postgres")

        assert "db.xyz.supabase.co/postgres" in text


class TestItRunsTheWayItIsDocumented:
    def test_invoking_the_file_directly_from_backend_works(self):
        # Not through the conftest that has already repaired sys.path. A
        # script in this repository once shipped with 28 green tests and an
        # ImportError on the documented command line.
        result = subprocess.run(
            [sys.executable, str(SCRIPTS_DIR / "reconcile_cost_basis.py"), "--help"],
            cwd=str(BACKEND_DIR),
            capture_output=True,
            text=True,
        )

        assert result.returncode == 0, result.stderr
        assert "reconcil" in (result.stdout + result.stderr).lower()


class TestTheWrongWorkingDirectory:
    """Run from anywhere but backend/, the dependency import is what fails.

    `uv run python ../scripts/reconcile_cost_basis.py` from frontend/ finds
    no uv project, gets a bare interpreter, and dies on
    `ModuleNotFoundError: No module named 'sqlmodel'` -- a message about a
    missing package, when the package is installed and the working
    directory is what is wrong. The owner hit exactly this.
    """

    def test_a_missing_sqlmodel_blames_the_working_directory(self):
        # Loaded as a SEPARATE module object rather than reloaded in place.
        # `importlib.reload` re-executes into the shared module dict, so the
        # classes this file imported at the top become stale aliases of the
        # rebound ones -- `pytest.raises(BrokerCostsUnusable)` then fails to
        # catch a BrokerCostsUnusable. The symptom is the one this
        # repository has already recorded twice: passes alone, red in the
        # full run, and red in somebody else's tests.
        import importlib.util

        spec = importlib.util.spec_from_file_location(
            "reconcile_cost_basis__isolated",
            SCRIPTS_DIR / "reconcile_cost_basis.py",
        )
        module = importlib.util.module_from_spec(spec)

        with mock.patch.dict(sys.modules, {"sqlmodel": None}):
            with pytest.raises(SystemExit) as exc:
                spec.loader.exec_module(module)

        message = str(exc.value)
        assert "backend" in message
        assert "uv run" in message


class TestAgainstBrokerFigures:
    """`--broker-costs` turns the report from a worksheet into a measurement.

    Until the broker's own averages are supplied, every unrealised figure on
    this report is suspect and the script refuses to total them. Once they
    are supplied the overstatement is measured rather than suspected, and a
    total is the whole point -- it is the size of the hole.
    """

    def _csv(self, tmp_path, text):
        p = tmp_path / "broker.csv"
        p.write_text(text, encoding="utf-8")
        return p

    def test_reads_broker_costs_keyed_by_ticker_and_account(self, tmp_path):
        path = self._csv(
            tmp_path,
            "ticker,account,broker_avg_cost\nVOO,RH,599.92\nQQQ,RH,585.36\n",
        )

        got = read_broker_costs(path)

        assert got[("VOO", "RH")] == pytest.approx(599.92)
        assert got[("QQQ", "RH")] == pytest.approx(585.36)

    def test_a_ticker_alone_is_not_a_key(self, tmp_path):
        # The same ticker sits in several accounts at different averages --
        # KWEB is in two on production, PLTR in two more at 31.52 and
        # 134.17. Keying on ticker would silently apply one account's cost
        # to another's shares.
        path = self._csv(
            tmp_path,
            "ticker,account,broker_avg_cost\nKWEB,Roth IRA,31.19\nKWEB,Spouse Roth IRA,44.02\n",
        )

        got = read_broker_costs(path)

        assert got[("KWEB", "Roth IRA")] == pytest.approx(31.19)
        assert got[("KWEB", "Spouse Roth IRA")] == pytest.approx(44.02)

    def test_rejects_a_duplicate_key_rather_than_keeping_the_last(self, tmp_path):
        # Two rows for one lot means the sheet disagrees with itself. Taking
        # either silently picks a number nobody chose.
        path = self._csv(
            tmp_path,
            "ticker,account,broker_avg_cost\nVOO,RH,599.92\nVOO,RH,612.00\n",
        )

        with pytest.raises(BrokerCostsUnusable) as exc:
            read_broker_costs(path)

        assert "VOO" in str(exc.value)

    def test_rejects_a_missing_column(self, tmp_path):
        path = self._csv(tmp_path, "ticker,account\nVOO,RH\n")

        with pytest.raises(BrokerCostsUnusable):
            read_broker_costs(path)

    def test_expands_a_tilde_in_the_path(self):
        # PowerShell does not expand ~ for a native exe, and Path does not
        # either, so the guard fires naming a file that is really there.
        with pytest.raises(BrokerCostsUnusable) as exc:
            read_broker_costs("~/definitely-not-here-9f3a.csv")

        assert "~" not in str(exc.value)

    def test_measures_the_overstatement_on_a_lot(self, session, tmp_path):
        acct = _account(session)
        _lot(session, acct, ticker="VOO", shares=33.05, avg_cost=478.30)
        _price(session, "VOO", 713.61)
        broker = {("VOO", "RH"): 599.92}

        row = build_report(session, user_id=USER, broker_costs=broker)[0]

        assert row.broker_avg_cost == pytest.approx(599.92)
        # 33.05 shares carried $121.62 a share too cheap.
        assert row.overstatement == pytest.approx(33.05 * (599.92 - 478.30))
        assert row.overstatement == pytest.approx(4019.54, abs=0.01)

    def test_a_lot_the_sheet_does_not_mention_is_not_called_correct(self, session):
        # Absent must not read as agreement. An unlisted lot has an unknown
        # overstatement, not one of zero, or the total silently understates
        # by however many lots were skipped.
        acct = _account(session)
        _lot(session, acct, ticker="VOO")
        _price(session, "VOO", 713.61)

        row = build_report(session, user_id=USER, broker_costs={})[0]

        assert row.broker_avg_cost is None
        assert row.overstatement is None

    def test_totals_only_what_was_actually_measured(self, session):
        acct = _account(session)
        _lot(session, acct, ticker="VOO", shares=33.05, avg_cost=478.30)
        _lot(session, acct, ticker="QQQ", shares=33.90, avg_cost=455.27)
        _lot(session, acct, ticker="TSLA", shares=15.0, avg_cost=292.21)
        _price(session, "VOO", 713.61)
        _price(session, "QQQ", 731.07)
        _price(session, "TSLA", 342.27)
        broker = {("VOO", "RH"): 599.92, ("QQQ", "RH"): 585.36}

        rows = build_report(session, user_id=USER, broker_costs=broker)
        text = format_report(rows, "somewhere", broker_costs=broker)

        assert "8,429" in text or "8,430" in text
        # And it says how much of the portfolio that total speaks for.
        assert "2 of 3" in text

    def test_without_broker_figures_it_still_refuses_to_total(self, session):
        acct = _account(session)
        _lot(session, acct)
        _price(session, "VOO", 713.61)

        text = format_report(build_report(session, user_id=USER), "somewhere")

        assert "deliberately absent" in text


class TestTheTemplate:
    """`--emit-template` writes the sheet the reader is about to fill in.

    Generated from the database rather than transcribed. Hand-copying 33
    rows of ticker and account is the same class of error this whole script
    exists to find, and a typo in the account column would silently drop a
    lot out of the measurement -- an unmatched key reads as "nobody checked
    it", which is indistinguishable from a lot genuinely left blank.
    """

    def test_emits_a_row_per_lot_with_the_cost_column_blank(self, session):
        acct = _account(session)
        _lot(session, acct, ticker="VOO")
        _lot(session, acct, ticker="QQQ")

        text = emit_template(build_report(session, user_id=USER))
        lines = text.strip().splitlines()

        assert lines[0] == "ticker,account,broker_avg_cost"
        assert lines[1] == "QQQ,RH,"
        assert lines[2] == "VOO,RH,"

    def test_what_it_emits_is_what_the_reader_parses_back(self, session, tmp_path):
        # The two halves must agree on the key. If the template wrote
        # "account" where the parser reads "Account", every row would come
        # back unmatched -- and unmatched looks exactly like not-filled-in.
        acct = _account(session, name="Roth IRA")
        _lot(session, acct, ticker="MCHI", shares=138.15, avg_cost=58.46)
        _price(session, "MCHI", 54.63)

        path = tmp_path / "t.csv"
        path.write_text(
            emit_template(build_report(session, user_id=USER)).replace(
                "MCHI,Roth IRA,", "MCHI,Roth IRA,61.00"
            ),
            encoding="utf-8",
        )
        costs = read_broker_costs(path)
        row = build_report(session, user_id=USER, broker_costs=costs)[0]

        assert row.broker_avg_cost == pytest.approx(61.00)
        assert row.overstatement == pytest.approx(138.15 * (61.00 - 58.46))

    def test_quotes_an_account_name_containing_a_comma(self, session):
        acct = _account(session, name="Chase, personal")
        _lot(session, acct, ticker="VOO")

        text = emit_template(build_report(session, user_id=USER))

        assert '"Chase, personal"' in text


class TestWhenTheDatabaseIsUnreachable:
    """A refused connection must name the URL it tried and the two fixes.

    The raw failure is forty lines of SQLAlchemy ending in pool/base.py.
    Nothing in it says which database was attempted or that DATABASE_URL
    fell back to backend/.env -- and the fallback is exactly what happens
    when the reader opens a new shell, since the production URL lives in an
    environment variable they set by hand.
    """

    def test_the_message_names_the_url_it_tried(self):
        text = explain_connection_failure(
            "postgresql://someone:hunter2@localhost:5433/stock_positions",
            Exception("connection refused"),
        )

        assert "localhost:5433" in text
        assert "DATABASE_URL" in text

    def test_it_does_not_leak_the_password(self):
        text = explain_connection_failure(
            "postgresql://someone:hunter2@localhost:5433/stock", Exception("nope")
        )

        assert "hunter2" not in text

    def test_main_turns_it_into_that_message_rather_than_a_traceback(
        self, tmp_path, monkeypatch
    ):
        from sqlalchemy.exc import OperationalError

        import reconcile_cost_basis as rc

        monkeypatch.setenv("DATABASE_URL", "postgresql://u:p@localhost:5433/db")

        def boom(*a, **kw):
            raise OperationalError("select 1", {}, Exception("refused"))

        monkeypatch.setattr(rc, "create_engine", boom)

        with pytest.raises(SystemExit) as exc:
            rc.main([])

        assert "localhost:5433" in str(exc.value)
        assert "p@" not in str(exc.value)


class TestTheHeadlineSaysWhichDirection:
    """A negative overstatement is an understatement, and must say so.

    Production came back at -35,418.82 under a line reading "OVERSTATED BY
    -35,418.82" -- a label true for only half its range, printed on the one
    line the reader takes away. EBAY alone understates by $43,641 and
    outweighs everything overstating, so the negative case is not exotic
    here; it is the actual answer.
    """

    def _view(self, session, app_cost, broker_cost):
        acct = _account(session)
        _lot(session, acct, ticker="VOO", shares=100.0, avg_cost=app_cost)
        _price(session, "VOO", 700.0)
        costs = {("VOO", "RH"): broker_cost}
        return format_report(
            build_report(session, user_id=USER, broker_costs=costs),
            "somewhere",
            broker_costs=costs,
        )

    def test_reports_an_overstatement_when_our_cost_is_too_low(self, session):
        text = self._view(session, app_cost=400.0, broker_cost=500.0)

        assert "OVERSTATED BY 10,000.00" in text
        assert "-10,000" not in text

    def test_reports_an_understatement_when_our_cost_is_too_high(self, session):
        text = self._view(session, app_cost=500.0, broker_cost=400.0)

        assert "UNDERSTATED BY 10,000.00" in text
        assert "OVERSTATED" not in text
        assert "-10,000" not in text

    def test_says_so_plainly_when_the_two_sides_agree(self, session):
        text = self._view(session, app_cost=500.0, broker_cost=500.0)

        assert "OVERSTATED" not in text
        assert "UNDERSTATED" not in text
        assert "agree" in text.lower()


class TestTheUnmeasuredCaveat:
    """The caveat about unmeasured lots only belongs when some are unmeasured.

    It printed unconditionally, so the run that confirmed every lot agreed
    also warned that lots nobody had supplied a figure for were not
    agreement -- of which there were none. Third instance in this file of a
    line true for only part of its range; the other two were the OVERSTATED
    headline and the row-level "invented".
    """

    def _text(self, session, covered):
        acct = _account(session)
        _lot(session, acct, ticker="VOO", shares=10.0, avg_cost=500.0)
        _lot(session, acct, ticker="QQQ", shares=10.0, avg_cost=400.0)
        _price(session, "VOO", 700.0)
        _price(session, "QQQ", 700.0)
        costs = {("VOO", "RH"): 550.0}
        if covered:
            costs[("QQQ", "RH")] = 450.0
        return format_report(
            build_report(session, user_id=USER, broker_costs=costs),
            "somewhere",
            broker_costs=costs,
        )

    def test_warns_while_some_lots_are_unmeasured(self, session):
        assert "NOT agreement" in self._text(session, covered=False)

    def test_stays_silent_once_every_lot_is_covered(self, session):
        text = self._text(session, covered=True)

        assert "NOT agreement" not in text
        assert "2 of 2 lots" in text


class TestAgainstBrokerShares:
    """`broker_shares` is the first INDEPENDENT check on the share counts.

    The database's shares came from `positions.md`, and `positions.md` was
    itself transcribed off a brokerage screen -- so the two agreeing has
    never proved anything. A count read out of the broker's own export does.

    The column is optional because the sheets already in the owner's hands
    do not have it, and a reader that demanded it would reject them.
    """

    def _csv(self, tmp_path, text, name="broker.csv"):
        p = tmp_path / name
        p.write_text(text, encoding="utf-8")
        return p

    def test_a_sheet_without_the_column_renders_exactly_as_it_did_before(
        self, session, tmp_path
    ):
        acct = _account(session)
        _lot(session, acct, ticker="VOO", shares=33.05, avg_cost=478.30)
        _price(session, "VOO", 713.61)
        path = self._csv(
            tmp_path, "ticker,account,broker_avg_cost\nVOO,RH,599.92\n"
        )
        costs = read_broker_costs(path)

        shares = read_broker_shares(path)
        rows = build_report(
            session, user_id=USER, broker_costs=costs, broker_shares=shares
        )

        assert shares == {}
        # Never 0.0 and never "agrees": nobody supplied a count for this lot.
        assert rows[0].broker_shares is None
        assert rows[0].share_disagreement is None
        # Byte-for-byte against the report built with no notion of the
        # column at all -- an added header or an extra blank line would
        # change every sheet the owner already has.
        before = format_report(
            build_report(session, user_id=USER, broker_costs=costs),
            "somewhere",
            broker_costs=costs,
        )
        assert format_report(rows, "somewhere", broker_costs=costs) == before

    def test_says_so_when_the_broker_holds_more_than_the_database(
        self, session, tmp_path
    ):
        acct = _account(session)
        _lot(session, acct, ticker="EBAY", shares=2_619.0, avg_cost=45.59)

        rows = build_report(
            session, user_id=USER, broker_shares={("EBAY", "RH"): 2_622.0}
        )
        text = format_report(rows, "somewhere")

        assert rows[0].share_disagreement == pytest.approx(3.0)
        assert "2,622" in text
        assert "3.0000 more at the broker" in text

    def test_says_so_in_the_other_direction_too(self, session, tmp_path):
        # The word, not the sign. Half the real rows will be on this side,
        # and a label that only reads correctly on one of them has shipped
        # from this file three times already.
        acct = _account(session)
        _lot(session, acct, ticker="EBAY", shares=2_625.0, avg_cost=45.59)

        rows = build_report(
            session, user_id=USER, broker_shares={("EBAY", "RH"): 2_622.0}
        )
        text = format_report(rows, "somewhere")

        assert rows[0].share_disagreement == pytest.approx(-3.0)
        assert "3.0000 fewer at the broker" in text
        assert "more at the broker" not in text

    def test_matching_counts_produce_no_share_warning_at_all(self, session):
        # Only asserting that a mismatch is reported would pass an
        # implementation that reports on every row.
        acct = _account(session)
        _lot(session, acct, ticker="EBAY", shares=2_622.0, avg_cost=45.59)

        rows = build_report(
            session, user_id=USER, broker_shares={("EBAY", "RH"): 2_622.0}
        )
        text = format_report(rows, "somewhere")

        # 0.0, not None: a count WAS supplied and it matched. Absence says
        # something else entirely.
        assert rows[0].share_disagreement == pytest.approx(0.0)
        assert "at the broker" not in text

    def test_a_blank_cell_is_no_count_rather_than_zero_shares(
        self, session, tmp_path
    ):
        # Zero shares at the broker would mean the position is gone -- the
        # loudest finding this report can make. An unfilled cell must not
        # produce it.
        acct = _account(session)
        _lot(session, acct, ticker="EBAY", shares=2_622.0, avg_cost=45.59)
        path = self._csv(
            tmp_path,
            "ticker,account,broker_avg_cost,broker_shares\nEBAY,RH,45.59,\n",
        )

        shares = read_broker_shares(path)
        rows = build_report(session, user_id=USER, broker_shares=shares)

        assert shares == {}
        assert rows[0].broker_shares is None
        assert rows[0].share_disagreement is None
        assert "at the broker" not in format_report(rows, "somewhere")

    def test_a_filled_cell_in_that_same_sheet_is_read(self, session, tmp_path):
        # The control for the case above: if the reader simply ignored the
        # column, the blank-cell test would pass for the wrong reason.
        path = self._csv(
            tmp_path,
            "ticker,account,broker_avg_cost,broker_shares\nEBAY,RH,45.59,2622\n",
        )

        assert read_broker_shares(path) == {("EBAY", "RH"): 2622.0}

    def test_one_flag_supplies_both_columns_to_the_run(self, tmp_path):
        # The wiring itself, not the two readers. Each reader is correct
        # on its own and the command could still pass only one of them
        # through -- the share column would then be silently inert with
        # every unit test green.
        from reconcile_cost_basis import broker_inputs

        path = self._csv(
            tmp_path,
            "ticker,account,broker_avg_cost,broker_shares\nEBAY,RH,45.59,2622\n",
        )

        costs, shares = broker_inputs(path)

        assert costs == {("EBAY", "RH"): 45.59}
        assert shares == {("EBAY", "RH"): 2622.0}

    def test_a_rounding_artefact_is_not_a_disagreement(self, session):
        # Real broker counts are fractional (DRIP lots run to four decimal
        # places), and both sides arrive here through float. Without the
        # same tolerance `share_gap` already uses, the report prints
        # "0.0000 more at the broker" -- a warning whose own number says
        # nothing is wrong.
        acct = _account(session)
        _lot(session, acct, ticker="EBAY", shares=2_622.0, avg_cost=45.59)

        rows = build_report(
            session, user_id=USER, broker_shares={("EBAY", "RH"): 2_622.0 + 1e-9}
        )

        assert rows[0].share_disagreement == 0.0
        assert "at the broker" not in format_report(rows, "somewhere")

    def test_a_real_fraction_of_a_share_is_still_a_disagreement(self, session):
        # The control: the tolerance must not swallow a difference a reader
        # would act on. 0.2007 shares is a whole DRIP lot on this book.
        acct = _account(session)
        _lot(session, acct, ticker="EBAY", shares=2_622.0, avg_cost=45.59)

        rows = build_report(
            session, user_id=USER, broker_shares={("EBAY", "RH"): 2_622.2007}
        )

        assert rows[0].share_disagreement == pytest.approx(0.2007)
        assert "0.2007 more at the broker" in format_report(rows, "somewhere")

    def test_a_duplicate_row_names_the_column_it_was_reading(self, tmp_path):
        # "appears twice with different costs" is wrong when the reader was
        # after the share count -- it sends the owner to look at a column
        # that may well agree.
        path = self._csv(
            tmp_path,
            "ticker,account,broker_avg_cost,broker_shares\n"
            "EBAY,RH,45.59,2622\nEBAY,RH,45.59,2600\n",
        )

        with pytest.raises(BrokerCostsUnusable) as err:
            read_broker_shares(path)

        assert "broker_shares" in str(err.value)


class TestTheBasisSourceColumn:
    """Which of the four provenances each row's figure carries.

    Optional, like `broker_shares`: the sheets already in the owner's hands
    have four columns and must keep working. Missing means `broker_sheet` --
    read off the broker's own screen -- because that is what filling the
    sheet by hand means.

    `computed_holdings` is NOT the same thing and is not defaulted to. That
    one is computed from a holdings export and is deliberately unequal to
    what the broker's screen says, so a reader who assumes they can verify it
    there is being misled.
    """

    def _csv(self, tmp_path, text, name="broker.csv"):
        p = tmp_path / name
        p.write_text(text, encoding="utf-8")
        return p

    def test_a_four_column_sheet_reads_every_row_as_broker_sheet(self, tmp_path):
        path = self._csv(
            tmp_path,
            "ticker,account,broker_avg_cost,broker_shares\n"
            "VOO,RH,599.92,33.05\nQQQ,RH,585.36,12\n",
        )

        assert read_broker_basis_sources(path) == {
            ("VOO", "RH"): "broker_sheet",
            ("QQQ", "RH"): "broker_sheet",
        }

    def test_a_sheet_without_even_the_shares_column_still_works(self, tmp_path):
        path = self._csv(
            tmp_path, "ticker,account,broker_avg_cost\nVOO,RH,599.92\n"
        )

        assert read_broker_basis_sources(path) == {("VOO", "RH"): "broker_sheet"}

    def test_a_stated_source_is_taken(self, tmp_path):
        path = self._csv(
            tmp_path,
            "ticker,account,broker_avg_cost,basis_source\n"
            "VOO,RH,599.92,broker_sheet\n"
            "EBAY,E*TRADE,45.5937,computed_holdings\n",
        )

        assert read_broker_basis_sources(path) == {
            ("VOO", "RH"): "broker_sheet",
            ("EBAY", "E*TRADE"): "computed_holdings",
        }

    def test_a_blank_cell_falls_back_to_broker_sheet(self, tmp_path):
        path = self._csv(
            tmp_path,
            "ticker,account,broker_avg_cost,basis_source\nVOO,RH,599.92,\n",
        )

        assert read_broker_basis_sources(path) == {("VOO", "RH"): "broker_sheet"}

    def test_a_source_this_sheet_cannot_claim_is_refused(self, tmp_path):
        # `markdown` and `recorded` describe values this application produced.
        # A sheet saying either of them would be asserting something it is
        # not in a position to know, and the write path would then stamp it
        # onto a lot as though somebody had checked.
        for bad in ("markdown", "recorded", "guessed"):
            path = self._csv(
                tmp_path,
                f"ticker,account,broker_avg_cost,basis_source\nVOO,RH,599.92,{bad}\n",
                name=f"broker-{bad}.csv",
            )
            with pytest.raises(BrokerCostsUnusable) as err:
                read_broker_basis_sources(path)
            assert bad in str(err.value)

    def test_a_duplicate_row_names_the_provenance_column_too(self, tmp_path):
        # The same failure the numeric readers already name their column for.
        # Reading only text, `present` is empty, so the message said "Reading
        # " and nothing -- pointing the owner at no column at all.
        path = self._csv(
            tmp_path,
            "ticker,account,broker_avg_cost,basis_source\n"
            "VOO,RH,599.92,broker_sheet\nVOO,RH,599.92,computed_holdings\n",
        )

        with pytest.raises(BrokerCostsUnusable) as err:
            read_broker_basis_sources(path)

        assert "basis_source" in str(err.value)
