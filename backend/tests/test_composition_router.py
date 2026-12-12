"""The composition endpoint.

Asserts BODY, not only status codes. A field the service computes but the
response model drops is invisible to every service-level test, and this
repository has shipped exactly that once -- the page read `undefined` and
threw.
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

    Cleared on both sides. The leading clear is load-bearing: other modules
    install a `get_current_user_id` override and never remove it, which
    would let the deliberately unauthenticated case below arrive already
    authenticated and answer 200.
    """
    app.dependency_overrides.clear()
    yield
    app.dependency_overrides.clear()


def _session(*, never_priced: bool = False) -> Session:
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    SQLModel.metadata.create_all(engine)
    session = Session(engine)

    # THREE lots so the two cuts are genuinely different partitions:
    # buckets merge AAA with CCC, accounts merge BBB with CCC. With one lot
    # per group both cuts produce identical numbers and a test named "a
    # different partition" would be describing something that never happens.
    for name, holdings in (("RH", {"AAA": 10.0}), ("Chase", {"BBB": 5.0, "CCC": 2.0})):
        account = Account(user_id="u1", name=name, tax_type=TaxType.taxable)
        session.add(account)
        session.commit()
        session.refresh(account)
        for ticker, shares in holdings.items():
            session.add(
                Lot(
                    user_id="u1",
                    account_id=account.id,
                    ticker=ticker,
                    current_shares=shares,
                    avg_cost=2.0,
                    avg_cost_source="markdown",
                )
            )
    if never_priced:
        account = session.exec(
            __import__("sqlmodel").select(Account).where(Account.name == "RH")
        ).first()
        session.add(
            Lot(
                user_id="u1",
                account_id=account.id,
                ticker="ILLQD",
                current_shares=3.0,
                avg_cost=7.0,
                avg_cost_source="markdown",
            )
        )
    session.add(TickerBucket(ticker="AAA", bucket="broad"))
    session.add(TickerBucket(ticker="BBB", bucket="china"))
    session.add(TickerBucket(ticker="CCC", bucket="broad"))
    session.commit()

    upsert_prices(
        session,
        [
            ("AAA", dt.date(2026, 1, 2), 10.0),
            ("AAA", dt.date(2026, 1, 5), 12.0),
            ("BBB", dt.date(2026, 1, 2), 20.0),
            ("BBB", dt.date(2026, 1, 5), 20.0),
            ("CCC", dt.date(2026, 1, 2), 50.0),
            ("CCC", dt.date(2026, 1, 5), 60.0),
        ],
    )
    return session


def _client(session: Session, *, authenticated: bool = True) -> TestClient:
    # A session INSTANCE, not a factory: a fresh session per request would
    # give every request its own empty database.
    app.dependency_overrides[get_session] = lambda: session
    if authenticated:
        app.dependency_overrides[get_current_user_id] = lambda: "u1"
    return TestClient(app)


class TestAuth:
    def test_no_token_is_refused(self):
        response = _client(_session(), authenticated=False).get("/api/composition")

        assert response.status_code == 401
        # And nothing of the series leaked alongside the refusal.
        assert "points" not in response.json()

    def test_a_nonsense_token_is_refused(self):
        response = _client(_session(), authenticated=False).get(
            "/api/composition", headers={"Authorization": "Bearer nonsense"}
        )

        assert response.status_code == 401


class TestBody:
    def test_the_body_carries_every_field_the_page_reads(self):
        """At the HTTP boundary, not only on the service return.

        The two are independently deployed, and a field the response model
        drops is invisible to every service-level test.
        """
        body = _client(_session()).get("/api/composition").json()

        assert [p["day"] for p in body["points"]] == ["2026-01-02", "2026-01-05"]
        # Absolute market value, NOT a percentage: the share view divides
        # in the browser so both views come off one series.
        # AAA 10 sh and CCC 2 sh are both broad; BBB 5 sh is china.
        assert body["points"][0]["groups"] == {
            "broad": pytest.approx(200.0),   # 10x10 + 2x50
            "china": pytest.approx(100.0),   # 5x20
        }
        assert body["points"][1]["groups"] == {
            "broad": pytest.approx(240.0),   # 10x12 + 2x60
            "china": pytest.approx(100.0),
        }
        # Order comes from the LAST day, so broad (240) precedes china (100).
        assert body["groups"] == ["broad", "china"]
        assert body["never_priced"] == 0
        assert body["never_priced_cost"] == pytest.approx(0.0)

    def test_the_body_counts_holdings_it_could_never_price(self):
        # The only observation point: a never-priced holding contributes 0
        # to every layer, so skipping it and counting it as zero draw the
        # same chart.
        body = _client(_session(never_priced=True)).get("/api/composition").json()

        assert body["never_priced"] == 1
        assert body["never_priced_cost"] == pytest.approx(21.0)  # 3 sh x $7

    def test_the_account_cut_is_a_different_partition_of_the_same_money(self):
        """Per-group values, not just the day total.

        Asserting only the total passes an implementation that attributes
        every lot to the wrong account -- the money still adds up. The
        partition really differs from the bucket cut here: buckets put AAA
        with CCC, accounts put BBB with CCC.
        """
        body = _client(_session()).get("/api/composition?dim=account").json()

        assert body["groups"] == ["Chase", "RH"]     # 220 then 120 on the last day
        assert body["points"][0]["groups"] == {
            "RH": pytest.approx(100.0),              # AAA 10x10
            "Chase": pytest.approx(200.0),           # BBB 5x20 + CCC 2x50
        }
        assert body["points"][1]["groups"] == {
            "RH": pytest.approx(120.0),              # AAA 10x12
            "Chase": pytest.approx(220.0),           # BBB 5x20 + CCC 2x60
        }

        # Same money, cut two ways -- and the two cuts are NOT the same
        # grouping, which is what makes the equality meaningful.
        by_bucket = _client(_session()).get("/api/composition").json()
        for cut, other in zip(body["points"], by_bucket["points"]):
            assert sum(cut["groups"].values()) == pytest.approx(sum(other["groups"].values()))
        assert set(body["groups"]) != set(by_bucket["groups"])


class TestNotOnTheMcpSurface:
    def test_the_endpoint_is_not_exposed_as_a_tool(self):
        """A page for a person, not data for a skill.

        Set membership, not a count: asserting `len(TARGET_OPERATIONS) > 0`
        would still pass with half the whitelist deleted.
        """
        from app.mcp_server import TARGET_OPERATIONS

        assert "get_composition" not in TARGET_OPERATIONS
        # And the whitelist is really populated, so the line above is not
        # passing because there is nothing to be in.
        assert len(TARGET_OPERATIONS) > 0


class TestQueryCount:
    def _count(self, lots: int) -> int:
        from sqlalchemy import event

        engine = create_engine(
            "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
        )
        SQLModel.metadata.create_all(engine)
        session = Session(engine)

        account = Account(user_id="u1", name="RH", tax_type=TaxType.taxable)
        session.add(account)
        session.commit()
        session.refresh(account)
        rows = []
        for i in range(lots):
            ticker = f"T{i:03d}"
            session.add(
                Lot(
                    user_id="u1",
                    account_id=account.id,
                    ticker=ticker,
                    current_shares=1.0,
                    avg_cost=1.0,
                    avg_cost_source="markdown",
                )
            )
            rows.append((ticker, dt.date(2026, 1, 2), 10.0))
            rows.append((ticker, dt.date(2026, 1, 5), 11.0))
        session.commit()
        upsert_prices(session, rows)

        seen = []

        def _tally(conn, cursor, statement, params, context, executemany):
            if statement.lstrip().upper().startswith("SELECT"):
                seen.append(statement)

        event.listen(engine, "before_cursor_execute", _tally)
        try:
            from app.services.composition import composition_series

            composition_series(session, user_id="u1", dimension="bucket")
        finally:
            event.remove(engine, "before_cursor_execute", _tally)
        return len(seen)

    def test_the_statement_count_does_not_grow_with_the_number_of_lots(self):
        """Counted, not timed.

        A round trip costs nothing on sqlite and on localhost, so timing is
        green whatever the shape. On the hosted database it is tens of
        milliseconds each, and this repository shipped 92 of them once.
        """
        assert self._count(3) == self._count(30)
