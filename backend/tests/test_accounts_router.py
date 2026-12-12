"""HTTP-level tests for /api/accounts.

`app.dependency_overrides` lives on the shared `app` object and leaks between
test modules, so every client factory here clears it first and installs only
what that test actually wants. The auth tests deliberately leave
`get_current_user_id` un-overridden -- overriding it would bypass the very
dependency they exist to check.
"""

import jwt
import pytest
from fastapi.testclient import TestClient
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, SQLModel, create_engine, select

from app.auth import get_current_user_id
from app.config import settings
from app.db import get_session
from app.main import app
from app.models import Account


@pytest.fixture(autouse=True)
def _clear_dependency_overrides():
    """Leave `app.dependency_overrides` as we found it.

    Without this, the `get_current_user_id` override installed below outlives
    this module and silently authenticates test_mcp_server's deliberately
    unauthenticated call, so its 401 assertion fails only when the full suite
    runs -- and passes when that file is run alone.
    """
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


def _token(user_id: str = "u1") -> str:
    return jwt.encode(
        {"sub": user_id, "aud": "authenticated"},
        settings.supabase_jwt_secret,
        algorithm="HS256",
    )


def test_post_account_returns_201_with_full_account():
    session = _session()
    client = _client(session)
    resp = client.post("/api/accounts", json={"name": "Roth IRA", "tax_type": "tax_free"})
    assert resp.status_code == 201, resp.text
    body = resp.json()
    assert body["name"] == "Roth IRA"
    assert body["tax_type"] == "tax_free"
    assert body["id"]
    assert body["created_at"]


def test_post_account_without_token_returns_401_and_writes_nothing():
    session = _session()
    client = _client(session, authenticated=False)
    resp = client.post("/api/accounts", json={"name": "Roth IRA", "tax_type": "tax_free"})
    assert resp.status_code == 401, resp.text
    assert session.exec(select(Account)).all() == []


def test_post_account_with_invalid_token_returns_401_and_writes_nothing():
    session = _session()
    client = _client(session, authenticated=False)
    forged = jwt.encode({"sub": "u1", "aud": "authenticated"}, "not-the-real-secret", algorithm="HS256")
    resp = client.post(
        "/api/accounts",
        json={"name": "Roth IRA", "tax_type": "tax_free"},
        headers={"Authorization": f"Bearer {forged}"},
    )
    assert resp.status_code == 401, resp.text
    assert session.exec(select(Account)).all() == []


def test_post_account_with_real_token_uses_sub_claim_as_user_id():
    session = _session()
    client = _client(session, authenticated=False)
    resp = client.post(
        "/api/accounts",
        json={"name": "Roth IRA", "tax_type": "tax_free"},
        headers={"Authorization": f"Bearer {_token('user-from-claim')}"},
    )
    assert resp.status_code == 201, resp.text
    assert session.exec(select(Account)).one().user_id == "user-from-claim"


def test_duplicate_name_returns_400_with_a_readable_detail():
    session = _session()
    client = _client(session)
    client.post("/api/accounts", json={"name": "Chase", "tax_type": "taxable"})
    resp = client.post("/api/accounts", json={"name": "Chase", "tax_type": "taxable"})
    assert resp.status_code == 400, resp.text
    detail = resp.json()["detail"]
    assert "Chase" in detail
    assert "IntegrityError" not in detail
    assert "UNIQUE constraint" not in detail


def test_unknown_tax_type_returns_400_not_422():
    session = _session()
    client = _client(session)
    resp = client.post("/api/accounts", json={"name": "X", "tax_type": "roth"})
    # 422 is what a TaxType-typed request field would produce; the whole point
    # of validating in the service is that the caller gets a 400 naming the
    # legal values instead of pydantic's error structure.
    assert resp.status_code != 422, resp.text
    assert resp.status_code == 400, resp.text
    detail = resp.json()["detail"]
    for legal in ("tax_free", "tax_deferred", "taxable"):
        assert legal in detail


def test_creation_still_works_on_same_client_after_a_duplicate_400():
    """Reuses ONE client/session across the failure and the recovery.

    A fresh session for the second create would pass regardless, which is
    exactly the regression this guards: an un-rolled-back failed INSERT makes
    every later statement on that session fail too.
    """
    session = _session()
    client = _client(session)
    client.post("/api/accounts", json={"name": "Chase", "tax_type": "taxable"})
    assert (
        client.post("/api/accounts", json={"name": "Chase", "tax_type": "taxable"}).status_code
        == 400
    )

    resp = client.post("/api/accounts", json={"name": "Fidelity", "tax_type": "taxable"})
    assert resp.status_code == 201, resp.text
    assert {a.name for a in session.exec(select(Account)).all()} == {"Chase", "Fidelity"}


def test_get_accounts_on_empty_db_returns_200_and_empty_list():
    session = _session()
    client = _client(session)
    resp = client.get("/api/accounts")
    # An empty portfolio is a valid state, not a missing resource -- a 404 here
    # would read as "the endpoint isn't there" to a caller bootstrapping a
    # fresh database.
    assert resp.status_code != 404, resp.text
    assert resp.status_code == 200, resp.text
    assert resp.json() == []


def test_get_accounts_returns_sorted_entries_with_position_count():
    session = _session()
    client = _client(session)
    for name in ("Schwab", "Chase", "Fidelity"):
        client.post("/api/accounts", json={"name": name, "tax_type": "taxable"})

    body = client.get("/api/accounts").json()
    assert [item["name"] for item in body] == ["Chase", "Fidelity", "Schwab"]
    for item in body:
        assert item["position_count"] == 0
        assert set(item) == {"id", "name", "tax_type", "created_at", "position_count"}


def test_get_accounts_without_token_returns_401():
    session = _session()
    client = _client(session, authenticated=False)
    assert client.get("/api/accounts").status_code == 401


def test_get_accounts_with_invalid_token_returns_401():
    session = _session()
    client = _client(session, authenticated=False)
    forged = jwt.encode({"sub": "u1", "aud": "authenticated"}, "not-the-real-secret", algorithm="HS256")
    resp = client.get("/api/accounts", headers={"Authorization": f"Bearer {forged}"})
    assert resp.status_code == 401, resp.text


def test_get_accounts_does_not_leak_other_users_accounts():
    session = _session()
    _client(session, user_id="u2").post(
        "/api/accounts", json={"name": "Theirs", "tax_type": "taxable"}
    )
    body = _client(session, user_id="u1").get("/api/accounts").json()
    assert body == []
