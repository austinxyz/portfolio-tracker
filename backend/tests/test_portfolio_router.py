from fastapi.testclient import TestClient
from sqlmodel import Session, SQLModel, create_engine
from sqlalchemy.pool import StaticPool

from app.main import app
from app.market_calendar import market_today
from app.services.prices import upsert_prices
from app.db import get_session
from app.models import Account, Lot, TaxType
from app.auth import get_current_user_id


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
    session.add(Lot(user_id="u1", account_id=account.id, ticker="NVDA",
                     current_shares=10, avg_cost=100.0, avg_cost_source="markdown"))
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


def test_get_portfolio_summary_endpoint():
    client = _client()
    resp = client.get("/api/portfolio/summary")
    assert resp.status_code == 200
    body = resp.json()
    assert body["total_market_value"] == 1500.0
