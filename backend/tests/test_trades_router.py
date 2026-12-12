from sqlmodel import Session, SQLModel, create_engine
from sqlalchemy.pool import StaticPool

from fastapi.testclient import TestClient

from app.main import app
from app.db import get_session
from app.models import Account, TaxType
from app.auth import get_current_user_id


def _client():
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    SQLModel.metadata.create_all(engine)
    session = Session(engine)
    account = Account(user_id="u1", name="Chase", tax_type=TaxType.taxable)
    session.add(account)
    session.commit()

    app.dependency_overrides[get_session] = lambda: session
    app.dependency_overrides[get_current_user_id] = lambda: "u1"
    return TestClient(app)


def test_post_trade_creates_lot():
    client = _client()
    resp = client.post("/api/trades", json={
        "ticker": "AVGO",
        "account": "Chase",
        "action": "buy",
        "shares": 5,
        "price": 400.0,
        "trade_date": "2026-01-01",
    })
    assert resp.status_code == 201
    body = resp.json()
    assert body["shares"] == 5


def test_post_trade_sell_too_much_returns_400():
    client = _client()
    resp = client.post("/api/trades", json={
        "ticker": "AVGO",
        "account": "Chase",
        "action": "sell",
        "shares": 5,
        "price": 400.0,
        "trade_date": "2026-01-01",
    })
    assert resp.status_code == 400
