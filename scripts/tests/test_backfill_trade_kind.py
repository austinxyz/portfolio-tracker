"""Tagging the EBAY vests, and the three ways this kind of script goes wrong.

WHAT IT DOES. `trades.action` has only buy and sell, so an RSU vest and a
cash purchase are the same row shape. Four buys -- one ticker at one broker,
all on one date -- are vests, and every sum of buys called "money I put in"
is too high by their whole market value. Their `note` already
says `RSU vest 1/4` .. `4/4`; this moves that fact into a column the
interface can trust, because `ilike '%rsu%'` is a predicate that drifts.

THREE FAILURE MODES, one test class each:

  * a dry run that returns early instead of walking the write path. It
    satisfies "the table did not change" while never exercising anything,
    and hides every conflict that only appears on the real run. Counting
    rows afterwards cannot tell the two apart -- `session.dirty` at the
    moment of rollback can.
  * a report printed AFTER the commit. That is a receipt, not a check. This
    repository shipped one: accounts and tax_type printed after commit, and
    tax_type cannot be changed once written.
  * a re-run that overwrites. Idempotence here means "leave what is already
    tagged alone and say so", not "write the same value again".
"""

from __future__ import annotations

from datetime import date

import pytest
from sqlmodel import Session, SQLModel, create_engine, select

from app.models import Account, Lot, TaxType, Trade, TradeAction

from backfill_trade_kind import TAG, backfill_trade_kind

USER = "u1"


@pytest.fixture()
def session():
    engine = create_engine("sqlite://")
    SQLModel.metadata.create_all(engine)
    with Session(engine) as s:
        yield s


def _lot(session, *, account="ETRADE", ticker="EBAY") -> Lot:
    acct = session.exec(select(Account).where(Account.name == account)).first()
    if acct is None:
        acct = Account(user_id=USER, name=account, tax_type=TaxType.taxable)
        session.add(acct)
        session.commit()
        session.refresh(acct)
    row = Lot(
        user_id=USER,
        account_id=acct.id,
        ticker=ticker,
        current_shares=190,
        avg_cost=93.61,
        avg_cost_source="markdown",
    )
    session.add(row)
    session.commit()
    session.refresh(row)
    return row


def _buy(session, lot, *, note=None, kind=None, action=TradeAction.buy):
    trade = Trade(
        lot_id=lot.id,
        action=action,
        shares=47.5,
        price=93.61,
        trade_date=date(2026, 3, 17),
        note=note,
        kind=kind,
    )
    session.add(trade)
    session.commit()
    return trade


def _four_vests(session):
    lot = _lot(session)
    for i in range(1, 5):
        _buy(session, lot, note=f"RSU vest {i}/4")
    return lot


def kinds_in(session) -> list[str | None]:
    return [t.kind for t in session.exec(select(Trade)).all()]


class TestTheDryRunIsTheDefault:
    def test_nothing_is_written_without_the_write_flag(self, session):
        _four_vests(session)

        backfill_trade_kind(session, user_id=USER, out=lambda _: None)

        assert kinds_in(session) == [None, None, None, None]

    def test_the_dry_run_had_something_pending_before_it_rolled_back(self, session):
        # The load-bearing one. Counting rows afterwards is satisfied by an
        # implementation that returns early having touched nothing -- which
        # exercises none of the write path and hides every conflict that
        # only surfaces on the real run.
        #
        # `session.dirty`, not `session.new`: this script only ever UPDATES
        # rows that already exist. A test written against `new` would be
        # empty on a correct implementation and prove the opposite thing.
        _four_vests(session)
        seen = {}

        backfill_trade_kind(
            session,
            user_id=USER,
            out=lambda _: None,
            before_rollback=lambda: seen.update(
                dirty=sorted(o.kind for o in session.dirty if isinstance(o, Trade))
            ),
        )

        assert seen["dirty"] == [TAG] * 4  # the path was walked
        assert kinds_in(session) == [None] * 4  # and then discarded


class TestTheReportComesBeforeTheWrite:
    def test_a_report_that_fails_stops_the_write(self, session):
        """Ordering, observed rather than asserted about.

        If the report is printed after the commit, an `out` that raises
        blows up with the rows already in the table. Printed before, the
        exception propagates with nothing written. A receipt cannot stop a
        bad write, which is the whole reason this ordering is required.
        """
        _four_vests(session)

        def explode(_line):
            raise RuntimeError("the report could not be printed")

        with pytest.raises(RuntimeError):
            backfill_trade_kind(session, user_id=USER, write=True, out=explode)

        session.rollback()
        assert kinds_in(session) == [None] * 4


class TestWriting:
    def test_the_write_flag_tags_all_four(self, session):
        _four_vests(session)

        plan = backfill_trade_kind(session, user_id=USER, write=True, out=lambda _: None)

        assert kinds_in(session) == [TAG] * 4
        assert plan.to_set == 4

    def test_a_rerun_leaves_the_tagged_rows_alone_and_says_so(self, session):
        _four_vests(session)
        backfill_trade_kind(session, user_id=USER, write=True, out=lambda _: None)

        plan = backfill_trade_kind(session, user_id=USER, write=True, out=lambda _: None)

        # Not "wrote the same value again". The second run has nothing to do,
        # and the expectation a re-run should be checked against is the
        # FLIPPED one -- 4 already tagged, 0 to set. Reading the first run's
        # numbers here would look like a failure and mean success.
        assert plan.to_set == 0
        assert plan.already == 4
        assert kinds_in(session) == [TAG] * 4


class TestWhatItRefusesToTouch:
    def test_a_cash_buy_in_another_account_is_left_alone(self, session):
        _four_vests(session)
        other = _lot(session, account="Chase", ticker="EBAY")
        _buy(session, other, note="cash")

        backfill_trade_kind(session, user_id=USER, write=True, out=lambda _: None)

        by_note = {t.note: t.kind for t in session.exec(select(Trade)).all()}
        assert by_note["cash"] is None

    def test_a_sale_is_never_tagged(self, session):
        # The five EBAY sales are ordinary disposals; the owner confirmed
        # 2026-08-26 that none is a sell-to-cover. A vest is an acquisition.
        lot = _four_vests(session)
        _buy(session, lot, note="sold some", action=TradeAction.sell)

        backfill_trade_kind(session, user_id=USER, write=True, out=lambda _: None)

        by_note = {t.note: t.kind for t in session.exec(select(Trade)).all()}
        assert by_note["sold some"] is None

    def test_an_unexpected_row_count_is_reported_rather_than_written_blindly(
        self, session
    ):
        # Five buys where four were expected means the assumption behind
        # this script no longer holds. Say so; do not tag the fifth because
        # it happens to match the ticker and account.
        lot = _four_vests(session)
        _buy(session, lot, note="a fifth buy nobody expected")
        lines: list[str] = []

        plan = backfill_trade_kind(session, user_id=USER, out=lines.append)

        assert plan.found == 5
        assert any("5" in line and "4" in line for line in lines)


class TestTheDocumentedInvocationActuallyRuns:
    """`cd backend && uv run python ../scripts/backfill_trade_kind.py`.

    Every test above imports the module, and `conftest.py` puts both
    `scripts/` and `backend/` on sys.path before it does. The documented
    invocation gets neither: running a script directly puts sys.path[0] at
    the SCRIPT's folder and does not add the working directory, so
    `import app.models` fails. This repository shipped exactly that -- 28
    green tests against a contract whose stated command could not start,
    flagged once as deferred and discovered six groups later.

    Only a subprocess can see it. --help rather than a real run: the import
    path is what breaks, and it breaks before argparse ever gets a chance.
    """

    def test_running_the_script_the_documented_way_resolves_its_imports(self):
        import subprocess
        import sys
        from pathlib import Path

        backend = Path(__file__).resolve().parent.parent.parent / "backend"
        script = Path("..") / "scripts" / "backfill_trade_kind.py"

        result = subprocess.run(
            [sys.executable, str(script), "--help"],
            cwd=backend,
            capture_output=True,
            text=True,
        )

        assert "ModuleNotFoundError" not in result.stderr, result.stderr
        assert result.returncode == 0, result.stderr
        assert "--write" in result.stdout


class TestWhenNothingMatches:
    def test_it_names_the_accounts_that_do_exist(self, session):
        """"Found 0" is a symptom; the account names are the diagnosis.

        Discovered by running this for real. The local database holds an
        `ETRADE` account under one user and an `E*TRADE` account under
        another -- BOTH SPELLINGS, in one database. Matching by exact string
        therefore has a silent-miss mode that looks identical to "already
        done", and the operator's next question is always "what IS it
        called". Answer it in the same breath.
        """
        _lot(session, account="E*TRADE", ticker="EBAY")
        lines: list[str] = []

        plan = backfill_trade_kind(session, user_id=USER, out=lines.append)

        assert plan.found == 0
        assert any("E*TRADE" in line for line in lines), lines


class TestTheRowCountComesFirst:
    def test_the_total_row_count_is_the_first_line(self, session):
        """Which database this reached, before any conclusion about it.

        Local and production differ here -- 141 against 134 on 2026-08-26 --
        and a script's own output cannot say which one it talked to. That is
        precisely the thing being established, so it goes first and it is
        the cheapest evidence available. On 2026-08-19 a verifier reported
        130 rows against what was believed to be the local container, which
        held 141: DATABASE_URL still carried a production value.

        Asserted on `out` rather than on main()'s stdout. Printed from
        main() this requirement has NO coverage at all: --help exits before
        reaching it, so removing the line turns nothing red.
        """
        _four_vests(session)
        lines: list[str] = []

        backfill_trade_kind(session, user_id=USER, out=lines.append)

        # Four trades in this session, and the count is line one -- ahead of
        # the candidate count, which is a different number about a subset.
        assert "4" in lines[0]
        assert "trades in this database" in lines[0]
