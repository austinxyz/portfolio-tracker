"""HTTP-level tests for /api/prices.

`app.dependency_overrides` lives on the shared `app` object and leaks between
test modules, so the autouse fixture below puts it back. Without it the
get_current_user_id override installed here authenticates test_mcp_server's
deliberately unauthenticated call, which then fails only in a full-suite run.
"""

from datetime import date
from unittest.mock import patch

import jwt
import pytest
from fastapi.testclient import TestClient
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, SQLModel, create_engine, select

from app.auth import get_current_user_id
from app.db import get_session
from app.main import app
from app.market_calendar import market_today
from app.market_data import FetchResult
from app.models import Account, Lot, LotStatus, Price, TaxType


@pytest.fixture(autouse=True)
def _clear_dependency_overrides():
    yield
    app.dependency_overrides.clear()


def _session() -> Session:
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    SQLModel.metadata.create_all(engine)
    return Session(engine)


def _client(session: Session, *, authenticated: bool = True, user_id: str = "u1"):
    app.dependency_overrides.clear()
    app.dependency_overrides[get_session] = lambda: session
    if authenticated:
        app.dependency_overrides[get_current_user_id] = lambda: user_id
    return TestClient(app)


def _forged_token() -> str:
    return jwt.encode({"sub": "u1", "aud": "authenticated"}, "not-the-real-secret", algorithm="HS256")


def test_post_prices_writes_every_row():
    session = _session()
    client = _client(session)
    resp = client.post(
        "/api/prices",
        json={"prices": [
            {"ticker": "NVDA", "price": 150.0, "as_of_date": "2026-08-10"},
            {"ticker": "AVGO", "price": 420.0, "as_of_date": "2026-08-10"},
        ]},
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["written"] == 2

    rows = session.exec(select(Price).order_by(Price.ticker)).all()
    assert [(r.ticker, r.as_of_date, r.price) for r in rows] == [
        ("AVGO", date(2026, 8, 10), 420.0),
        ("NVDA", date(2026, 8, 10), 150.0),
    ]


def test_post_prices_without_token_returns_401_and_writes_nothing():
    session = _session()
    client = _client(session, authenticated=False)
    resp = client.post(
        "/api/prices", json={"prices": [{"ticker": "NVDA", "price": 150.0, "as_of_date": "2026-08-10"}]}
    )
    assert resp.status_code == 401, resp.text
    assert session.exec(select(Price)).all() == []


def test_post_prices_with_invalid_token_returns_401_and_writes_nothing():
    session = _session()
    client = _client(session, authenticated=False)
    resp = client.post(
        "/api/prices",
        json={"prices": [{"ticker": "NVDA", "price": 150.0, "as_of_date": "2026-08-10"}]},
        headers={"Authorization": f"Bearer {_forged_token()}"},
    )
    assert resp.status_code == 401, resp.text
    assert session.exec(select(Price)).all() == []


@pytest.mark.parametrize("bad_price", [0.0, -1.5])
def test_non_positive_price_returns_400_not_422(bad_price):
    """A zero would read as "this position is worthless" downstream.

    400 rather than 422 keeps the error shape consistent with the rest of
    the API -- the validation lives in the service, not in a Pydantic
    constraint that would reject before the handler runs.
    """
    session = _session()
    client = _client(session)
    resp = client.post(
        "/api/prices", json={"prices": [{"ticker": "NVDA", "price": bad_price, "as_of_date": "2026-08-10"}]}
    )
    assert resp.status_code != 422, resp.text
    assert resp.status_code == 400, resp.text
    assert "positive" in resp.json()["detail"]
    assert session.exec(select(Price)).all() == []


@pytest.mark.parametrize("bad_date", ["not-a-date", "2026-13-45", ""])
def test_unparseable_as_of_date_returns_400_not_422(bad_date):
    """422 is what a Pydantic `date` field would produce.

    The whole reason as_of_date is parsed in the service is that this
    capability promises 400 with a readable message -- the same trap
    design D2 avoided for tax_type.
    """
    session = _session()
    client = _client(session)
    resp = client.post(
        "/api/prices", json={"prices": [{"ticker": "NVDA", "price": 150.0, "as_of_date": bad_date}]}
    )
    assert resp.status_code != 422, resp.text
    assert resp.status_code == 400, resp.text
    assert "as_of_date" in resp.json()["detail"]
    assert session.exec(select(Price)).all() == []


@pytest.mark.parametrize("bad_price", ["NaN", "Infinity", "-Infinity"])
def test_non_finite_price_returns_400(bad_price):
    """NaN slips past a `<= 0` check -- every comparison with NaN is False.

    Stored, it would poison market value silently: NaN propagates through
    the arithmetic and the total becomes NaN with no failing row to blame.
    """
    session = _session()
    client = _client(session)
    resp = client.post(
        "/api/prices",
        content=f'{{"prices": [{{"ticker": "NVDA", "price": {bad_price}, "as_of_date": "2026-08-10"}}]}}',
        headers={"Content-Type": "application/json"},
    )
    assert resp.status_code == 400, resp.text
    assert session.exec(select(Price)).all() == []


def test_one_bad_price_rejects_the_whole_batch_without_partial_writes():
    """Validation happens before any write, so a batch is all-or-nothing."""
    session = _session()
    client = _client(session)
    resp = client.post(
        "/api/prices",
        json={"prices": [
            {"ticker": "NVDA", "price": 150.0, "as_of_date": "2026-08-10"},
            {"ticker": "AVGO", "price": -1.0, "as_of_date": "2026-08-10"},
        ]},
    )
    assert resp.status_code == 400, resp.text
    assert session.exec(select(Price)).all() == []


# --- refresh ------------------------------------------------------------


def _seed_lots(session: Session) -> None:
    """NVDA active under u1, AVGO active under u2, INTC closed under u1."""
    u1 = Account(user_id="u1", name="Chase", tax_type=TaxType.taxable)
    u2 = Account(user_id="u2", name="Schwab", tax_type=TaxType.taxable)
    session.add(u1)
    session.add(u2)
    session.commit()
    session.refresh(u1)
    session.refresh(u2)
    session.add(Lot(user_id="u1", account_id=u1.id, ticker="NVDA",
                    current_shares=10, avg_cost=100.0, avg_cost_source="markdown", status=LotStatus.active))
    session.add(Lot(user_id="u2", account_id=u2.id, ticker="AVGO",
                    current_shares=5, avg_cost=400.0, avg_cost_source="markdown", status=LotStatus.active))
    session.add(Lot(user_id="u1", account_id=u1.id, ticker="INTC",
                    current_shares=0, avg_cost=30.0, avg_cost_source="markdown", status=LotStatus.closed))
    session.commit()


def test_refresh_covers_every_active_ticker_regardless_of_owner():
    """Prices are public data, so the caller's user_id does not scope them.

    u1's token triggers the refresh, but u2's AVGO gets a price too -- a
    per-user scope would mean whoever refreshes first silently decides what
    everyone else can see.
    """
    session = _session()
    _seed_lots(session)
    client = _client(session, user_id="u1")

    with patch("app.services.prices.fetch_closes") as fetch:
        fetch.return_value = [
            ("NVDA", market_today(), 150.0), ("AVGO", market_today(), 420.0),
        ]
        resp = client.post("/api/prices/refresh")

    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert sorted(body["fetched"]) == ["AVGO", "NVDA"]
    assert body["failed"] == []

    requested = sorted(fetch.call_args.args[0])
    assert requested == ["AVGO", "NVDA"], "closed lots must not be fetched"

    stored = {r.ticker: r.price for r in session.exec(select(Price)).all()}
    assert stored == {"NVDA": 150.0, "AVGO": 420.0}


def test_refresh_stores_under_the_date_the_bar_carries():
    """Not under the run date -- that was the old behaviour and the bug.

    The stub returns bars for two days that are both in the past; if the
    handler filed rows by the clock they would all land on today.
    """
    session = _session()
    _seed_lots(session)
    client = _client(session)

    with patch("app.services.prices.fetch_closes") as fetch:
        fetch.return_value = [
            ("NVDA", date(2026, 8, 11), 150.0),
            ("NVDA", date(2026, 8, 12), 151.0),
        ]
        resp = client.post("/api/prices/refresh")

    assert {r.as_of_date for r in session.exec(select(Price)).all()} == {
        date(2026, 8, 11), date(2026, 8, 12),
    }
    assert market_today() not in {r.as_of_date for r in session.exec(select(Price)).all()}
    assert resp.json()["trading_days"] == 2


def test_refresh_reports_failures_without_losing_the_successes():
    session = _session()
    _seed_lots(session)
    client = _client(session)

    with patch("app.services.prices.fetch_closes") as fetch:
        # AVGO comes back with no bars at all -- delisted, or simply absent
        # from the window. It is reported, not raised.
        fetch.return_value = [("NVDA", market_today(), 150.0)]
        resp = client.post("/api/prices/refresh")

    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["fetched"] == ["NVDA"]
    assert body["failed"] == ["AVGO"]
    assert {r.ticker for r in session.exec(select(Price)).all()} == {"NVDA"}


def test_refresh_on_an_empty_database_is_not_an_error():
    """A fresh deployment has no lots yet; that is a no-op, not a failure."""
    session = _session()
    client = _client(session)

    with patch("app.services.prices.fetch_closes") as fetch:
        fetch.return_value = []
        resp = client.post("/api/prices/refresh")

    assert resp.status_code == 200, resp.text
    assert resp.json() == {"fetched": [], "failed": [], "trading_days": 0}


def test_refresh_without_token_returns_401_and_fetches_nothing():
    session = _session()
    _seed_lots(session)
    client = _client(session, authenticated=False)

    with patch("app.services.prices.fetch_closes") as fetch:
        resp = client.post("/api/prices/refresh")

    assert resp.status_code == 401, resp.text
    assert fetch.call_count == 0
    assert session.exec(select(Price)).all() == []


# --- the window parameters ------------------------------------------------

def test_a_malformed_date_is_a_400_and_explicitly_not_a_422():
    """400, and the != 422 is the whole point of asserting it.

    Declaring `start: date` on the handler would make Pydantic reject before
    the body runs and answer 422 with its own error shape, and the
    `except ValueError -> 400` this capability promises would never execute.
    "422 also rejected it" looks identical to correct behaviour unless the
    test says otherwise.
    """
    session = _session()
    _seed_lots(session)
    client = _client(session)

    with patch("app.services.prices.fetch_closes") as fetch:
        fetch.return_value = []
        resp = client.post("/api/prices/refresh?start=2026-13-45")

    assert resp.status_code != 422, resp.text
    assert resp.status_code == 400, resp.text
    assert fetch.call_count == 0, "nothing may be fetched on a rejected window"


def test_an_inverted_window_is_refused():
    session = _session()
    _seed_lots(session)
    client = _client(session)

    with patch("app.services.prices.fetch_closes") as fetch:
        fetch.return_value = []
        resp = client.post("/api/prices/refresh?start=2026-08-14&end=2026-08-11")

    assert resp.status_code != 422, resp.text
    assert resp.status_code == 400, resp.text
    assert fetch.call_count == 0


def test_the_window_reaches_the_fetch_as_given():
    session = _session()
    _seed_lots(session)
    client = _client(session)

    with patch("app.services.prices.fetch_closes") as fetch:
        fetch.return_value = []
        client.post("/api/prices/refresh?start=2026-01-01&end=2026-08-14")

    args = fetch.call_args.args
    assert args[1] == date(2026, 1, 1)
    assert args[2] == date(2026, 8, 14)
