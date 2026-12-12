"""Setting a ticker's bucket over HTTP, and through MCP.

The console is read-only, so this endpoint is the only way a bucket gets
assigned outside the one-off backfill -- same shape as create_account and
set_position_targets, which is also how the owner actually writes.

Two return codes that must not be confused, both of which this repository
has got wrong before:

  * an illegal bucket value is 400. Declaring the field as an enum would
    make Pydantic reject it BEFORE the handler runs, returning 422 and its
    own error structure -- the `except ValueError -> 400` never executes.
  * a misspelled field is 422. Without extra="forbid" it is silently
    dropped and the request returns 200 having changed nothing, which over
    MCP is the worst available outcome: the model reads success and never
    retries.
"""

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, SQLModel, create_engine, select

from app.auth import get_current_user_id
from app.db import get_session
from app.main import app
from app.models import TickerBucket

USER = "user-under-test"


@pytest.fixture()
def session():
    # StaticPool + check_same_thread: TestClient runs the handler on
    # another thread, and the default SQLite connection refuses that.
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    SQLModel.metadata.create_all(engine)
    with Session(engine) as s:
        yield s


@pytest.fixture()
def client(session):
    # One session INSTANCE, not a factory: a factory hands every request a
    # fresh empty database, and multi-step tests then fail in ways that
    # point at the business logic.
    app.dependency_overrides[get_session] = lambda: session
    app.dependency_overrides[get_current_user_id] = lambda: USER
    yield TestClient(app)
    # Overrides live on a module-level dict shared by every test file, so
    # they leak across files unless cleared here.
    app.dependency_overrides.clear()


def buckets_in(session):
    return {b.ticker: b.bucket for b in session.exec(select(TickerBucket)).all()}


class TestAssigningABucket:
    def test_a_ticker_gets_its_bucket(self, client, session):
        r = client.put("/api/tickers/KWEB/bucket", json={"bucket": "china"})

        assert r.status_code == 200
        assert r.json()["ticker"] == "KWEB"
        assert r.json()["bucket"] == "china"
        assert buckets_in(session) == {"KWEB": "china"}

    def test_reassigning_replaces_rather_than_adds(self, client, session):
        client.put("/api/tickers/KWEB/bucket", json={"bucket": "china"})

        r = client.put("/api/tickers/KWEB/bucket", json={"bucket": "blue_chip"})

        assert r.status_code == 200
        assert buckets_in(session) == {"KWEB": "blue_chip"}

    def test_a_ticker_nobody_holds_can_be_classified(self, client, session):
        # The table is a dictionary, not a mirror of the holdings. There are
        # no lots at all in this test, and the row is still legal -- "decide
        # the bucket before buying it" is a normal thing to do, and such a
        # row contributes to no total.
        r = client.put("/api/tickers/RKLB/bucket", json={"bucket": "thematic"})

        assert r.status_code == 200
        assert buckets_in(session) == {"RKLB": "thematic"}


class TestTheTwoRejectionCodes:
    def test_an_illegal_bucket_is_400_not_422(self, client, session):
        r = client.put("/api/tickers/KWEB/bucket", json={"bucket": "other"})

        assert r.status_code == 400
        # Explicit: declaring the field as an enum would make Pydantic
        # reject this before the handler runs and answer 422, and "422 also
        # counts as rejected" looks identical from the outside.
        assert r.status_code != 422
        assert "other" in r.text
        assert buckets_in(session) == {}

    def test_an_unknown_field_alongside_a_valid_one_is_422(self, client, session):
        # BOTH fields, and that is the whole test. Sending only the
        # misspelled key returns 422 because `bucket` is MISSING -- which
        # happens with or without extra="forbid", so that version of this
        # test passes for a reason that has nothing to do with what it
        # claims to check. A probe caught exactly that here.
        #
        # With the valid field present, dropping extra="forbid" makes this
        # a 200 that silently ignores the typo. Over MCP that is the worst
        # outcome available: the model reads success and never retries.
        r = client.put(
            "/api/tickers/KWEB/bucket",
            json={"bucket": "china", "buckets": "blue_chip"},
        )

        assert r.status_code == 422
        assert buckets_in(session) == {}

    def test_a_missing_field_is_also_422(self, client, session):
        # The neighbouring case, kept separate so neither can stand in for
        # the other.
        r = client.put("/api/tickers/KWEB/bucket", json={"bukcet": "china"})

        assert r.status_code == 422
        assert buckets_in(session) == {}


class TestItRequiresAToken:
    def test_no_token_is_401(self, session):
        # Only the session is overridden -- the auth dependency is left
        # real, which is the whole point of this case.
        app.dependency_overrides[get_session] = lambda: session
        try:
            r = TestClient(app).put("/api/tickers/KWEB/bucket",
                                    json={"bucket": "china"})
        finally:
            app.dependency_overrides.clear()

        assert r.status_code == 401
        assert buckets_in(session) == {}
