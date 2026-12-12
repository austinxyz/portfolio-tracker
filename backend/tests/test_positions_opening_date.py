"""`PositionOut.opening_date` — the day-0 baseline, passed through as-is.

The whole point of these tests is that the field is *not* derived. The
`Jan1开盘余额` rows that data-import wrote deliberately create no Trade, so a
lot with a baseline has its earliest trade *after* that baseline. Deriving
the opening date from the earliest trade would therefore be systematically
late, and late in a way nothing would ever flag -- the number looks like a
plausible date either way.
"""

from datetime import date

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session, SQLModel, create_engine
from sqlalchemy.pool import StaticPool

from app.auth import get_current_user_id
from app.db import get_session
from app.main import app
from app.market_calendar import market_today
from app.models import Account, Lot, LotStatus, TaxType, Trade, TradeAction
from app.services.prices import upsert_prices


@pytest.fixture(autouse=True)
def _clear_dependency_overrides():
    """Leave app.dependency_overrides as we found it.

    The overrides live on the shared `app` object and outlive this module;
    a leaked get_current_user_id override authenticates other modules'
    deliberately unauthenticated cases.
    """
    yield
    app.dependency_overrides.clear()


def _client(opening_date: date | None, with_trade: bool = False) -> TestClient:
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    SQLModel.metadata.create_all(engine)
    session = Session(engine)
    account = Account(user_id="u1", name="Chase", tax_type=TaxType.taxable)
    session.add(account)
    session.commit()
    session.refresh(account)

    lot = Lot(
        user_id="u1",
        account_id=account.id,
        ticker="NVDA",
        current_shares=10,
        avg_cost=100.0, avg_cost_source="markdown",
        status=LotStatus.active,
        opening_date=opening_date,
    )
    session.add(lot)
    session.commit()
    session.refresh(lot)

    if with_trade:
        session.add(
            Trade(
                lot_id=lot.id,
                action=TradeAction.buy,
                shares=10,
                price=100.0,
                trade_date=date(2024, 3, 12),
            )
        )
        session.commit()

    upsert_prices(session, [("NVDA", market_today(), 150.0)])

    # One session instance, not a factory -- a factory hands every request a
    # fresh empty database.
    app.dependency_overrides[get_session] = lambda: session
    app.dependency_overrides[get_current_user_id] = lambda: "u1"
    return TestClient(app)


def test_list_returns_the_baseline_date_when_the_lot_has_one():
    client = _client(opening_date=date(2026, 1, 1))
    resp = client.get("/api/positions")
    assert resp.status_code == 200
    assert resp.json()[0]["opening_date"] == "2026-01-01"


def test_list_returns_null_when_the_lot_has_no_baseline():
    client = _client(opening_date=None)
    resp = client.get("/api/positions")
    assert resp.status_code == 200
    body = resp.json()[0]
    assert "opening_date" in body, "the key must be present even when empty"
    assert body["opening_date"] is None


def test_baseline_is_not_derived_from_the_earliest_trade():
    """A lot with trades but no baseline stays null.

    This is the one that matters. `2024-03-12` is a real buy on this lot and
    an entirely plausible-looking answer -- which is exactly why a fallback
    to the earliest trade would go unnoticed.
    """
    client = _client(opening_date=None, with_trade=True)
    resp = client.get("/api/positions")
    assert resp.status_code == 200
    body = resp.json()[0]
    assert body["opening_date"] is None
    assert body["opening_date"] != "2024-03-12"


def test_single_position_endpoint_returns_the_same_value():
    client = _client(opening_date=date(2026, 1, 1))
    listed = client.get("/api/positions").json()[0]
    single = client.get("/api/positions/NVDA").json()
    assert single["opening_date"] == "2026-01-01"
    assert single["opening_date"] == listed["opening_date"]
