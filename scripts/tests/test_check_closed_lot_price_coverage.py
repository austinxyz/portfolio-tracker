"""The coverage probe, including the way the runbook says to call it.

One of these runs the script as a subprocess. That is not ceremony: this
repository shipped a script whose documented invocation could not work --
`sys.path[0]` is the script's own directory when it is executed directly, so
`import app.models` failed -- while twenty-eight tests stayed green, because
every one of them imported it through a conftest that had already fixed the
path. Only a real invocation reaches that.
"""

import datetime as dt
import io
import os
import subprocess
import sys
from pathlib import Path

from sqlalchemy.pool import StaticPool
from sqlmodel import Session, SQLModel, create_engine

from app.models import Account, Lot, LotStatus, Price, TaxType, Trade, TradeAction

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from check_closed_lot_price_coverage import report  # noqa: E402

SCRIPT = Path(__file__).resolve().parents[1] / "check_closed_lot_price_coverage.py"


def _session() -> Session:
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    SQLModel.metadata.create_all(engine)
    return Session(engine)


def _lot(session, ticker, *, shares, status, sell_on=None):
    # One account per lot: (user_id, name) is unique, and these helpers
    # are called more than once per test.
    account = Account(user_id="u1", name=f"acct-{ticker}", tax_type=TaxType.taxable)
    session.add(account)
    session.commit()
    session.refresh(account)
    lot = Lot(
        user_id="u1",
        account_id=account.id,
        ticker=ticker,
        current_shares=shares,
        avg_cost=1.0,
        avg_cost_source="markdown",
        status=status,
    )
    session.add(lot)
    session.commit()
    session.refresh(lot)
    if sell_on:
        session.add(
            Trade(
                lot_id=lot.id,
                action=TradeAction.sell,
                shares=10.0,
                price=5.0,
                trade_date=dt.date.fromisoformat(sell_on),
            )
        )
        session.commit()
    return lot


def _prices(session, ticker, days):
    for day in days:
        session.add(Price(ticker=ticker, as_of_date=dt.date.fromisoformat(day), price=5.0))
    session.commit()


def _run(session):
    out = io.StringIO()
    gaps = report(session, out=out)
    return gaps, out.getvalue()


def test_a_fully_priced_cleared_lot_reports_no_gap():
    session = _session()
    _lot(session, "KEPT", shares=10.0, status=LotStatus.active)
    _lot(session, "SOLD", shares=0.0, status=LotStatus.closed, sell_on="2026-01-08")
    _prices(session, "KEPT", ["2026-01-05", "2026-01-06", "2026-01-07", "2026-01-08"])
    _prices(session, "SOLD", ["2026-01-05", "2026-01-06", "2026-01-07"])

    gaps, text = _run(session)

    assert gaps == 0
    assert "3/3 days priced" in text
    assert "GAP" not in text


def test_a_cleared_lot_missing_days_is_flagged():
    session = _session()
    _lot(session, "KEPT", shares=10.0, status=LotStatus.active)
    _lot(session, "DARK", shares=0.0, status=LotStatus.closed, sell_on="2026-01-08")
    _prices(session, "KEPT", ["2026-01-05", "2026-01-06", "2026-01-07", "2026-01-08"])
    _prices(session, "DARK", ["2026-01-05"])

    gaps, text = _run(session)

    assert gaps == 1
    assert "1/3 days priced" in text
    assert "GAP" in text


def test_the_row_counts_come_before_the_table():
    # The cheapest way to tell which database was reached, and it is only
    # useful if the runner sees it before the findings rather than after.
    session = _session()
    _lot(session, "KEPT", shares=10.0, status=LotStatus.active)
    _prices(session, "KEPT", ["2026-01-05"])

    _, text = _run(session)

    assert text.index("lots: ") < text.index("nothing to check")


def test_a_lot_cleared_before_the_window_is_not_checked():
    session = _session()
    _lot(session, "KEPT", shares=10.0, status=LotStatus.active)
    _lot(session, "OLD", shares=0.0, status=LotStatus.closed, sell_on="2025-12-01")
    _prices(session, "KEPT", ["2026-01-05", "2026-01-06"])

    gaps, text = _run(session)

    assert gaps == 0
    assert "OLD" not in text


def test_the_documented_invocation_works():
    """Run it the way the docstring says to, from backend/.

    Asserting on the failure message rather than success: without a
    DATABASE_URL this cannot connect, and what matters here is that it got
    far enough to say so -- an import error would look entirely different.
    """
    env = {**os.environ, "DATABASE_URL": "postgresql://u:p@127.0.0.1:1/nope"}
    proc = subprocess.run(
        [sys.executable, str(SCRIPT)],
        cwd=str(Path(__file__).resolve().parents[2] / "backend"),
        capture_output=True,
        text=True,
        env=env,
        timeout=60,
    )

    combined = proc.stdout + proc.stderr
    assert "ModuleNotFoundError" not in combined, combined
    assert "ImportError" not in combined, combined
    # It reached the connection attempt, which means every import resolved.
    assert "127.0.0.1:1/nope" in combined or "could not connect" in combined.lower(), combined
