import jwt
import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session, SQLModel, create_engine
from sqlalchemy.pool import StaticPool

from app.main import app
from app.config import settings
from app.market_calendar import market_today
from app.services.prices import upsert_prices
from app.db import get_session
from app.models import Account, Lot, LotStatus, TaxType
from app.auth import get_current_user_id


@pytest.fixture(autouse=True)
def _clear_dependency_overrides():
    """Leave app.dependency_overrides as we found it.

    The overrides live on the shared `app` object and outlive this module.
    The auth tests below deliberately run without a get_current_user_id
    override; without this fixture they would be authenticated by whatever
    an earlier test left behind, and would leak into test_mcp_server's
    deliberately unauthenticated call in the other direction.
    """
    yield
    app.dependency_overrides.clear()


def _client(price: float = 150.0):
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    SQLModel.metadata.create_all(engine)
    session = Session(engine)
    account = Account(user_id="u1", name="Chase", tax_type=TaxType.taxable)
    session.add(account)
    session.commit()
    session.refresh(account)
    lot = Lot(user_id="u1", account_id=account.id, ticker="NVDA",
              current_shares=10, avg_cost=100.0, avg_cost_source="markdown", status=LotStatus.active)
    session.add(lot)
    session.commit()

    app.dependency_overrides[get_session] = lambda: session
    app.dependency_overrides[get_current_user_id] = lambda: "u1"
    _seed_prices(session, price)
    return TestClient(app)


def _seed_prices(session, price: float) -> None:
    """Give every held ticker today's price.

    Prices live in the database now, so these tests write rows rather than
    patching the lookup -- patching would exercise the mock instead of the
    read path under test.
    """
    from sqlmodel import select

    from app.models import Lot

    tickers = {lot.ticker for lot in session.exec(select(Lot)).all()}
    upsert_prices(session, [(t, market_today(), price) for t in tickers])


def test_get_positions_endpoint():
    client = _client()
    resp = client.get("/api/positions")
    assert resp.status_code == 200
    body = resp.json()
    assert len(body) == 1
    assert body[0]["ticker"] == "NVDA"
    assert body[0]["market_value"] == 1500.0


def test_get_position_endpoint():
    client = _client()
    resp = client.get("/api/positions/NVDA")
    assert resp.status_code == 200
    body = resp.json()
    assert body["ticker"] == "NVDA"
    assert body["market_value"] == 1500.0


def test_get_position_endpoint_not_found():
    client = _client()
    resp = client.get("/api/positions/DOESNOTEXIST")
    assert resp.status_code == 404


def _client_with_active_and_closed_lots(price: float = 150.0):
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    SQLModel.metadata.create_all(engine)
    session = Session(engine)
    account = Account(user_id="u1", name="Chase", tax_type=TaxType.taxable)
    session.add(account)
    session.commit()
    session.refresh(account)
    session.add(Lot(user_id="u1", account_id=account.id, ticker="NVDA",
                     current_shares=10, avg_cost=100.0, avg_cost_source="markdown", status=LotStatus.active))
    session.add(Lot(user_id="u1", account_id=account.id, ticker="OLDPOS",
                     current_shares=0, avg_cost=0.0, avg_cost_source="markdown", status=LotStatus.closed))
    session.commit()

    app.dependency_overrides[get_session] = lambda: session
    app.dependency_overrides[get_current_user_id] = lambda: "u1"
    _seed_prices(session, price)
    return TestClient(app)


def test_get_positions_endpoint_defaults_to_active_only():
    client = _client_with_active_and_closed_lots()
    resp = client.get("/api/positions")
    assert resp.status_code == 200
    tickers = {p["ticker"] for p in resp.json()}
    assert tickers == {"NVDA"}


def test_get_positions_endpoint_status_all_returns_closed_too():
    client = _client_with_active_and_closed_lots()
    resp = client.get("/api/positions", params={"status": "all"})
    assert resp.status_code == 200
    tickers = {p["ticker"] for p in resp.json()}
    assert tickers == {"NVDA", "OLDPOS"}


def test_get_position_endpoint_ambiguous_account_returns_400():
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    SQLModel.metadata.create_all(engine)
    session = Session(engine)
    chase = Account(user_id="u1", name="Chase", tax_type=TaxType.taxable)
    fidelity = Account(user_id="u1", name="Fidelity", tax_type=TaxType.taxable)
    session.add(chase)
    session.add(fidelity)
    session.commit()
    session.refresh(chase)
    session.refresh(fidelity)
    session.add(Lot(user_id="u1", account_id=chase.id, ticker="KWEB",
                     current_shares=10, avg_cost=30.0, avg_cost_source="markdown", status=LotStatus.active))
    session.add(Lot(user_id="u1", account_id=fidelity.id, ticker="KWEB",
                     current_shares=5, avg_cost=25.0, avg_cost_source="markdown", status=LotStatus.active))
    session.commit()

    app.dependency_overrides[get_session] = lambda: session
    app.dependency_overrides[get_current_user_id] = lambda: "u1"
    client = TestClient(app)

    resp = client.get("/api/positions/KWEB")
    assert resp.status_code == 400
    assert "Chase" in resp.json()["detail"]
    assert "Fidelity" in resp.json()["detail"]


# --- authentication -----------------------------------------------------
#
# These deliberately leave get_current_user_id un-overridden -- overriding it
# would bypass the very dependency they exist to check.


def _unauthenticated_client() -> TestClient:
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    SQLModel.metadata.create_all(engine)
    session = Session(engine)
    app.dependency_overrides.clear()
    app.dependency_overrides[get_session] = lambda: session
    return TestClient(app)


def _forged_token() -> str:
    return jwt.encode({"sub": "u1", "aud": "authenticated"}, "not-the-real-secret", algorithm="HS256")


def test_get_positions_without_token_returns_401():
    client = _unauthenticated_client()
    assert client.get("/api/positions").status_code == 401


def test_get_positions_with_invalid_token_returns_401():
    client = _unauthenticated_client()
    resp = client.get("/api/positions", headers={"Authorization": f"Bearer {_forged_token()}"})
    assert resp.status_code == 401, resp.text


def test_get_position_without_token_returns_401():
    client = _unauthenticated_client()
    assert client.get("/api/positions/NVDA").status_code == 401


def test_get_position_with_invalid_token_returns_401():
    client = _unauthenticated_client()
    resp = client.get(
        "/api/positions/NVDA", headers={"Authorization": f"Bearer {_forged_token()}"}
    )
    assert resp.status_code == 401, resp.text


def test_real_token_reaches_the_data():
    """Proves the 401s above come from auth, not from a broken client.

    Without this, all four could pass because the fixture is misconfigured
    rather than because the dependency works.
    """
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    SQLModel.metadata.create_all(engine)
    session = Session(engine)
    account = Account(user_id="real-user", name="Chase", tax_type=TaxType.taxable)
    session.add(account)
    session.commit()
    session.refresh(account)
    session.add(Lot(user_id="real-user", account_id=account.id, ticker="NVDA",
                    current_shares=10, avg_cost=100.0, avg_cost_source="markdown", status=LotStatus.active))
    session.commit()

    app.dependency_overrides.clear()
    app.dependency_overrides[get_session] = lambda: session
    client = TestClient(app)

    good = jwt.encode(
        {"sub": "real-user", "aud": "authenticated"},
        settings.supabase_jwt_secret,
        algorithm="HS256",
    )
    resp = client.get("/api/positions", headers={"Authorization": f"Bearer {good}"})
    assert resp.status_code == 200, resp.text
    assert [p["ticker"] for p in resp.json()] == ["NVDA"]


# --- new detail fields over HTTP ----------------------------------------


NEW_FIELDS = {"stop", "target1", "target2", "price"}


def test_positions_list_exposes_the_new_detail_fields():
    client = _client()
    body = client.get("/api/positions").json()
    assert NEW_FIELDS.issubset(body[0]), sorted(body[0])
    assert body[0]["price"] == 150.0
    assert body[0]["stop"] is None


def test_single_position_exposes_the_new_detail_fields():
    client = _client()
    body = client.get("/api/positions/NVDA").json()
    assert NEW_FIELDS.issubset(body), sorted(body)
    assert body["price"] == 150.0


def test_the_list_endpoint_carries_each_level_state_and_the_order_date():
    """The SHALL names BOTH endpoints. The two share one dataclass, so the
    fields are structurally present either way -- which is exactly why a
    reviewer flagged that nothing here would notice if the list stopped
    carrying them. `response_model` filtering is per route."""
    client = _client()

    client.patch(
        "/api/positions/NVDA",
        json={"stop": 23.0, "stop_order": "live", "order_as_of": "2026-10-17"},
    )
    row = client.get("/api/positions").json()[0]

    assert row["stop_order"] == "live"
    assert row["target1_order"] is None
    assert row["order_as_of"] == "2026-10-17"
