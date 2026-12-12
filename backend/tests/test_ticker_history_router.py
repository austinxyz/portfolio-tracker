"""The single-ticker endpoint.

Asserts BODY, not only status codes. A field the service computes but the
response model drops is invisible to every service-level test -- the last
round shipped exactly that and the page read `undefined` and threw.
"""

import datetime as dt

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, SQLModel, create_engine

from app.auth import get_current_user_id
from app.db import get_session
from app.main import app
from app.models import Account, AnnualBaseline, Lot, TaxType, Trade, TradeAction
from app.services.prices import upsert_prices


@pytest.fixture(autouse=True)
def _no_override_leak():
    """`app.dependency_overrides` is one shared dict on one shared app.

    Cleared on both sides. The leading clear is load-bearing: other modules
    install a `get_current_user_id` override and never remove it, which
    would let the deliberately unauthenticated case below arrive already
    authenticated and answer 200.
    """
    app.dependency_overrides.clear()
    yield
    app.dependency_overrides.clear()


def _session_with(*, priced: bool = True) -> Session:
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
        ticker="AAA",
        current_shares=110.0,
        avg_cost=33.87,                      # acquisition
        avg_cost_source="markdown",
    )
    session.add(lot)
    session.commit()
    session.refresh(lot)

    session.add(
        AnnualBaseline(
            user_id="u1",
            lot_id=lot.id,
            as_of_date=dt.date(2026, 1, 1),
            shares=100.0,
            price_per_share=188.62,          # the year-start mark, not the cost
            source="jan1_statement",
        )
    )
    session.add(
        Trade(
            lot_id=lot.id,
            action=TradeAction.buy,
            shares=10.0,
            price=200.0,
            fees=0.0,
            trade_date=dt.date(2026, 3, 3),
        )
    )
    session.commit()

    if priced:
        upsert_prices(
            session,
            [
                ("AAA", dt.date(2026, 3, 2), 190.0),
                ("AAA", dt.date(2026, 3, 3), 200.0),
            ],
        )
    return session


def _client(session: Session, *, authenticated: bool = True) -> TestClient:
    # A session INSTANCE, not a factory: a fresh session per request would
    # give every request its own empty database, and the failure would read
    # like a business-logic bug rather than a fixture one.
    app.dependency_overrides[get_session] = lambda: session
    if authenticated:
        app.dependency_overrides[get_current_user_id] = lambda: "u1"
    return TestClient(app)


class TestAuth:
    def test_no_token_is_refused(self):
        session = _session_with()
        client = _client(session, authenticated=False)

        response = client.get("/api/ticker/AAA")

        assert response.status_code == 401
        # And nothing of the series leaked alongside the refusal.
        assert "points" not in response.json()

    def test_a_nonsense_token_is_refused(self):
        session = _session_with()
        client = _client(session, authenticated=False)

        response = client.get(
            "/api/ticker/AAA", headers={"Authorization": "Bearer nonsense"}
        )

        assert response.status_code == 401


class TestShape:
    def test_the_body_carries_every_field_the_page_reads(self):
        """At the HTTP boundary, not only on the service return.

        The two are independently deployed, and a field the response model
        drops is invisible to every service-level test.
        """
        session = _session_with()
        client = _client(session)

        body = client.get("/api/ticker/AAA").json()

        assert body["ticker"] == "AAA"
        assert [p["day"] for p in body["points"]] == ["2026-03-02", "2026-03-03"]
        assert body["points"][0]["price"] == pytest.approx(190.0)
        assert body["points"][0]["break_before"] is False
        assert body["no_prices"] is False

        assert len(body["fills"]) == 1
        assert body["fills"][0]["action"] == "buy"
        assert body["fills"][0]["price"] == pytest.approx(200.0)
        assert body["fills"][0]["account"] == "Chase"
        assert body["fills"][0]["at"] == pytest.approx(1.0)

    def test_the_body_carries_both_bases_separately(self):
        """The two figures differ by more than five times here, on purpose.

        Production NVDA is $33.87 acquired against a $188.62 year-start
        mark. Shipping one of them under a name that fits the other is a
        mistake this repository has already made at a cost of $17,100.
        """
        session = _session_with()
        client = _client(session)

        lot = client.get("/api/ticker/AAA").json()["lots"][0]

        assert lot["account"] == "Chase"
        assert lot["acquisition"] == pytest.approx(33.87)
        # (100 x 188.62 + 10 x 200) / 110 = 20862 / 110
        assert lot["annual_basis"] == pytest.approx(20862 / 110)
        assert lot["unavailable"] is None
        assert lot["acquisition"] != pytest.approx(lot["annual_basis"])
        # Steps arrive already positioned. The client must not look the day
        # up: a step dated off the trading calendar is not in `points`, and
        # a failed lookup put it at the left edge, drawing the cost line
        # backwards across the chart.
        assert lot["steps"][0]["at"] == pytest.approx(0.0)
        assert lot["steps"][-1]["day"] == "2026-03-03"
        assert lot["steps"][-1]["at"] == pytest.approx(1.0)

    def test_a_ticker_with_no_prices_says_so(self):
        session = _session_with(priced=False)
        client = _client(session)

        body = client.get("/api/ticker/AAA").json()

        assert body["no_prices"] is True
        assert body["points"] == []


class TestNotOnTheMcpSurface:
    def test_the_endpoint_is_not_exposed_as_a_tool(self):
        """A page for a person, not data for a skill -- same as the trend
        endpoint."""
        from app.mcp_server import TARGET_OPERATIONS

        assert "get_ticker_history" not in TARGET_OPERATIONS


class TestRefusalReachesTheBody:
    """The refusal states, driven through the DB path and out over HTTP.

    They were pinned at the `cost_line` unit level and the happy path was
    pinned at the boundary, but nothing drove a refusal all the way out.
    The wiring is a passthrough today, which is exactly the kind of thing a
    later refactor breaks without any test noticing -- and a field the
    response model drops is invisible to every service-level test.
    """

    def _session_without_baseline(self) -> Session:
        engine = create_engine(
            "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
        )
        SQLModel.metadata.create_all(engine)
        session = Session(engine)

        account = Account(user_id="u1", name="RH", tax_type=TaxType.taxable)
        session.add(account)
        session.commit()
        session.refresh(account)
        # Held at year start -- 70.305 shares and not one recorded trade --
        # with no baseline row. `VTI | RH` in production is exactly this.
        session.add(
            Lot(
                user_id="u1",
                account_id=account.id,
                ticker="VTI",
                current_shares=70.305,
                avg_cost=348.48,
                avg_cost_source="markdown",
            )
        )
        session.commit()
        upsert_prices(session, [("VTI", dt.date(2026, 3, 2), 350.0)])
        return session

    def test_the_body_says_which_refusal_it_was(self):
        session = self._session_without_baseline()
        client = _client(session)

        lot = client.get("/api/ticker/VTI").json()["lots"][0]

        assert lot["unavailable"] == "no_baseline"
        assert lot["steps"] == []
        assert lot["annual_basis"] is None
        # The acquisition figure survives the refusal: it comes from the
        # lot, not from the replay, and the page still has something true
        # to show.
        assert lot["acquisition"] == pytest.approx(348.48)
