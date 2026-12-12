"""The trend endpoint.

Asserts BODY, not only status codes. A router in this repository once
returned 200 with every row shaped like a receipt instead of a ledger line,
because a local class silently shadowed an imported response model -- the
status code, the routing, the auth and the parameter validation were all
correct and only a body assertion noticed.
"""

import datetime as dt

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, SQLModel, create_engine

from app.auth import get_current_user_id
from app.db import get_session
from app.main import app
from app.models import Account, Lot, TaxType, TickerBucket
from app.services.prices import upsert_prices


@pytest.fixture(autouse=True)
def _no_override_leak():
    """`app.dependency_overrides` is one shared dict on one shared app.

    Cleared on BOTH sides, and the leading clear is not belt-and-braces:
    other modules in this suite install a `get_current_user_id` override
    and never remove it, so the deliberately unauthenticated case below
    arrives already authenticated and returns 200. It passes when this file
    runs alone and fails only on a full run -- observed here, and the same
    shape once turned a 401 assertion in the MCP tests into a 200.

    The trailing clear stops this file doing the same to everyone else.
    """
    app.dependency_overrides.clear()
    yield
    app.dependency_overrides.clear()


def _session_with(*, priced: bool = True, benchmark: bool = True) -> Session:
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    SQLModel.metadata.create_all(engine)
    session = Session(engine)

    account = Account(user_id="u1", name="Chase", tax_type=TaxType.taxable)
    session.add(account)
    session.commit()
    session.refresh(account)
    session.add(
        Lot(
            user_id="u1",
            account_id=account.id,
            ticker="AAA",
            current_shares=100.0,
            avg_cost=10.0,
            avg_cost_source="markdown",
        )
    )
    session.commit()

    rows = []
    if priced:
        rows += [
            ("AAA", dt.date(2026, 3, 2), 10.0),
            ("AAA", dt.date(2026, 3, 3), 11.0),
        ]
    if benchmark:
        rows += [
            ("SPY", dt.date(2026, 3, 2), 500.0),
            ("SPY", dt.date(2026, 3, 3), 505.0),
            ("QQQ", dt.date(2026, 3, 2), 400.0),
            ("QQQ", dt.date(2026, 3, 3), 408.0),
        ]
    if rows:
        upsert_prices(session, rows)
    return session


def _client(session: Session, *, authenticated: bool = True) -> TestClient:
    # A session INSTANCE, not a factory: handing back a fresh session per
    # request gives every request its own empty database, and the failure
    # reads like a business-logic bug rather than a fixture one.
    app.dependency_overrides[get_session] = lambda: session
    if authenticated:
        app.dependency_overrides[get_current_user_id] = lambda: "u1"
    return TestClient(app)


class TestAuth:
    def test_without_a_token_the_endpoint_refuses(self):
        session = _session_with()
        client = _client(session, authenticated=False)

        response = client.get("/api/trend")

        assert response.status_code == 401
        # The body too: a 401 produced by something other than the auth
        # dependency -- a crash mapped to 401, say -- would satisfy the
        # status code alone.
        assert "detail" in response.json()

    def test_a_garbage_token_is_refused(self):
        session = _session_with()
        client = _client(session, authenticated=False)

        response = client.get("/api/trend", headers={"Authorization": "Bearer nonsense"})

        assert response.status_code == 401
        assert "detail" in response.json()
        # And nothing of the series leaked alongside the refusal.
        assert "points" not in response.json()


class TestTheNewFieldsCrossTheWire:
    """Service-level assertions cannot see the response model.

    A field can be produced correctly and still be absent from the body if
    the response model does not declare it, and every test that calls the
    service directly stays green while it is.
    """

    def test_the_body_carries_all_three_new_fields(self):
        client = _client(_session_with())

        point = client.get("/api/trend").json()["points"][-1]

        # 100 shares at 11.0 on the second day.
        assert point["value"] == pytest.approx(1100.0)
        assert point["segment"] == pytest.approx(10.0)
        assert point["outside_segment"] == 0

    def test_the_first_point_sends_nulls_not_zeroes(self):
        client = _client(_session_with())

        point = client.get("/api/trend").json()["points"][0]

        # Serialised as JSON null. `0` here would assert a flat day and an
        # empty exclusion list, and neither is true of a point with no
        # segment behind it at all.
        assert point["segment"] is None
        assert point["outside_segment"] is None


class TestShape:
    def test_the_body_carries_the_series_and_the_five_figures(self):
        session = _session_with()
        client = _client(session)

        body = client.get("/api/trend").json()

        assert body["portfolio_return"] == pytest.approx(10.0)
        assert body["benchmark_returns"]["SPY"] == pytest.approx(1.0)
        assert body["benchmark_returns"]["QQQ"] == pytest.approx(2.0)
        assert body["excess_pp"]["SPY"] == pytest.approx(9.0)
        assert body["excess_pp"]["QQQ"] == pytest.approx(8.0)
        assert body["benchmarks"] == ["SPY", "QQQ"]
        assert body["unavailable_benchmarks"] == []
        # Per point too, or the headline could be plural over a series
        # that still carries one curve.
        assert set(body["points"][0]["benchmarks"]) == {"SPY", "QQQ"}
        # Asserted at the HTTP boundary, not only on the service return.
        # The two are independently deployed, and a field the service
        # computes but the response model drops is invisible to every
        # service-level test -- the page then reads `undefined` and throws.
        assert body["missing_benchmark_days"] == {"SPY": 0, "QQQ": 0}
        assert body["start"] == "2026-03-02"
        assert body["end"] == "2026-03-03"
        assert [p["day"] for p in body["points"]] == ["2026-03-02", "2026-03-03"]
        assert body["points"][0]["portfolio"] == pytest.approx(0.0)
        assert body["points"][-1]["portfolio"] == pytest.approx(10.0)

    def test_a_portfolio_with_no_benchmark_prices_says_so_and_still_draws(self):
        session = _session_with(benchmark=False)
        client = _client(session)

        body = client.get("/api/trend").json()

        assert body["unavailable_benchmarks"] == ["SPY", "QQQ"]
        assert body["benchmarks"] == []
        # Still drawn. The chart losing its comparison lines must not
        # cost the reader their own curve.
        assert [p["day"] for p in body["points"]] == ["2026-03-02", "2026-03-03"]
        assert body["start"] == "2026-03-02"


class TestSliceParameter:
    """Parsed AND applied here, in one change.

    Splitting the two last time left a commit that accepted the parameters
    and ignored them -- a version where `?bucket=broad` quietly returned
    everything. These cases assert the answer CHANGES, which is the only
    thing an accepted-and-ignored implementation fails.
    """

    def _two_accounts(self) -> Session:
        engine = create_engine(
            "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
        )
        SQLModel.metadata.create_all(engine)
        session = Session(engine)

        for name, ticker in [("Roth IRA", "KWEB"), ("Chase", "AAA")]:
            account = Account(user_id="u1", name=name, tax_type=TaxType.taxable)
            session.add(account)
            session.commit()
            session.refresh(account)
            session.add(
                Lot(
                    user_id="u1",
                    account_id=account.id,
                    ticker=ticker,
                    current_shares=100.0,
                    avg_cost=1.0,
                    avg_cost_source="markdown",
                )
            )
        session.commit()
        upsert_prices(
            session,
            [
                ("KWEB", dt.date(2026, 3, 2), 10.0),
                ("KWEB", dt.date(2026, 3, 3), 20.0),     # doubles
                ("AAA", dt.date(2026, 3, 2), 10.0),
                ("AAA", dt.date(2026, 3, 3), 10.0),      # flat
                ("SPY", dt.date(2026, 3, 2), 500.0),
                ("SPY", dt.date(2026, 3, 3), 505.0),
            ],
        )
        return session

    def test_an_account_slice_changes_the_answer(self):
        client = _client(self._two_accounts())

        whole = client.get("/api/trend").json()["portfolio_return"]
        sliced = client.get("/api/trend", params={"slice": "acct:Roth IRA"}).json()

        assert whole == pytest.approx(50.0)          # one doubles, one flat
        assert sliced["portfolio_return"] == pytest.approx(100.0)

    def test_a_bucket_slice_changes_the_answer(self):
        session = self._two_accounts()
        session.add(TickerBucket(ticker="KWEB", bucket="china"))
        session.commit()
        client = _client(session)

        sliced = client.get("/api/trend", params={"slice": "bucket:china"}).json()

        assert sliced["portfolio_return"] == pytest.approx(100.0)

    def test_a_malformed_slice_is_answered_with_everything(self):
        client = _client(self._two_accounts())

        response = client.get("/api/trend", params={"slice": "not-a-slice"})

        # 200 and the whole portfolio, NOT 422: the URL is external input
        # and a stale bookmark must not become an error page.
        assert response.status_code == 200
        assert response.json()["portfolio_return"] == pytest.approx(50.0)
