"""`GET /api/trades?action=` -- the direction filter.

The 400-not-422 assertions are the point of testing this over HTTP rather
than only in the service. Typed as `Literal["buy", "sell"]`, a bad value is
rejected by Pydantic before the handler body runs, answering 422 in
Pydantic's own error shape; the `except ValueError` that turns it into this
API's 400 never gets a chance. This repository has made that mistake twice
already, so the cases assert `!= 422` explicitly -- without it, a route
typed the wrong way looks exactly as correct.
"""

from datetime import date

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, SQLModel, create_engine

from app.auth import get_current_user_id
from app.db import get_session
from app.main import app
from app.models import Account, Lot, LotStatus, TaxType, Trade, TradeAction


@pytest.fixture(autouse=True)
def _clear_dependency_overrides():
    """dependency_overrides is a dict on the shared `app`; without this it
    leaks into whatever test file runs next."""
    yield
    app.dependency_overrides.clear()


def _client() -> TestClient:
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    SQLModel.metadata.create_all(engine)
    session = Session(engine)

    lots = {}
    for account_name, ticker in (("Chase", "NVDA"), ("Roth", "KWEB")):
        account = Account(user_id="u1", name=account_name, tax_type=TaxType.taxable)
        session.add(account)
        session.commit()
        session.refresh(account)
        lot = Lot(
            user_id="u1",
            account_id=account.id,
            ticker=ticker,
            current_shares=10,
            avg_cost=100.0, avg_cost_source="markdown",
            status=LotStatus.active,
        )
        session.add(lot)
        session.commit()
        session.refresh(lot)
        lots[account_name] = lot

    # Two dates so ordering stays checkable, and both directions in both
    # accounts so the AND combination has something to narrow.
    rows = [
        ("Chase", TradeAction.buy, date(2024, 1, 10)),
        ("Chase", TradeAction.sell, date(2024, 3, 20)),
        ("Roth", TradeAction.buy, date(2024, 2, 15)),
        ("Roth", TradeAction.sell, date(2024, 4, 1)),
    ]
    for account_name, action, when in rows:
        session.add(
            Trade(
                lot_id=lots[account_name].id,
                action=action,
                shares=1,
                price=100.0,
                trade_date=when,
            )
        )
    session.commit()

    # One session instance, not a factory -- a factory hands every request
    # a fresh empty database.
    app.dependency_overrides[get_session] = lambda: session
    app.dependency_overrides[get_current_user_id] = lambda: "u1"
    return TestClient(app)


def test_only_buys():
    resp = _client().get("/api/trades", params={"action": "buy"})
    assert resp.status_code == 200
    body = resp.json()
    assert len(body) == 2
    assert {row["action"] for row in body} == {"buy"}


def test_only_sells():
    resp = _client().get("/api/trades", params={"action": "sell"})
    assert resp.status_code == 200
    body = resp.json()
    assert len(body) == 2
    assert {row["action"] for row in body} == {"sell"}


def test_omitting_it_returns_both_directions():
    """Absent is not a default direction.

    A filter that quietly meant "buy" when unset would look right on the
    buy view and wrong nowhere obvious.
    """
    body = _client().get("/api/trades").json()
    assert {row["action"] for row in body} == {"buy", "sell"}
    assert len(body) == 4


def test_combines_with_the_other_filters():
    resp = _client().get("/api/trades", params={"account": "Chase", "action": "sell"})
    assert resp.status_code == 200
    body = resp.json()
    assert len(body) == 1
    assert body[0]["account"] == "Chase"
    assert body[0]["action"] == "sell"


def test_a_value_it_does_not_know_is_400_and_not_422():
    resp = _client().get("/api/trades", params={"action": "nonsense"})
    assert resp.status_code == 400
    # The load-bearing half. 422 would also be "rejected", and would mean
    # the parameter is typed rather than validated.
    assert resp.status_code != 422


def test_uppercase_is_rejected():
    """`BUY` is not `buy`.

    Accepting it would put two spellings in the read API that the write
    path (record_trade) does not accept, so the same value would be legal
    to filter by and illegal to record.
    """
    resp = _client().get("/api/trades", params={"action": "BUY"})
    assert resp.status_code == 400
    assert resp.status_code != 422


def test_the_filter_does_not_disturb_the_ordering():
    body = _client().get("/api/trades", params={"action": "buy"}).json()
    dates = [row["trade_date"] for row in body]
    assert dates == sorted(dates, reverse=True), "newest first, same as unfiltered"
