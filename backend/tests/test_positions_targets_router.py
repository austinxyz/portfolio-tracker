"""PATCH /api/positions/{ticker} -- setting stop / target levels.

The HTTP layer has to preserve a distinction the service layer works hard to
keep: a field absent from the JSON body means "leave it", a field present and
null means "clear it". If the route just forwards all three fields
unconditionally, that distinction is flattened here and nothing downstream
can recover it -- which is why the null-clearing tests below are the point of
this file.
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
from app.market_calendar import market_today
from app.models import Account, Lot, LotStatus, TaxType
from app.services.prices import upsert_prices


@pytest.fixture(autouse=True)
def _clear_dependency_overrides():
    yield
    app.dependency_overrides.clear()


def _session(*lots: tuple[str, str, LotStatus]) -> Session:
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    SQLModel.metadata.create_all(engine)
    session = Session(engine)
    accounts: dict[str, Account] = {}
    for account_name, ticker, status in lots:
        if account_name not in accounts:
            account = Account(user_id="u1", name=account_name, tax_type=TaxType.taxable)
            session.add(account)
            session.commit()
            session.refresh(account)
            accounts[account_name] = account
        session.add(
            Lot(
                user_id="u1",
                account_id=accounts[account_name].id,
                ticker=ticker,
                current_shares=10 if status is LotStatus.active else 0,
                avg_cost=100.0, avg_cost_source="markdown",
                status=status,
            )
        )
    session.commit()
    upsert_prices(session, [(t, market_today(), 150.0) for _, t, _ in lots])
    return session


def _client(session: Session, *, authenticated: bool = True) -> TestClient:
    app.dependency_overrides.clear()
    app.dependency_overrides[get_session] = lambda: session
    if authenticated:
        app.dependency_overrides[get_current_user_id] = lambda: "u1"
    return TestClient(app)


def _stored(session: Session, ticker: str) -> Lot:
    return session.exec(select(Lot).where(Lot.ticker == ticker)).first()


def _forged_token() -> str:
    return jwt.encode({"sub": "u1", "aud": "authenticated"}, "not-the-real-secret", algorithm="HS256")


ONE_ACTIVE = (("Chase", "NVDA", LotStatus.active),)


def test_patch_sets_stop_and_returns_the_position():
    session = _session(*ONE_ACTIVE)
    client = _client(session)

    resp = client.patch("/api/positions/NVDA", json={"stop": 95.0})

    assert resp.status_code == 200, resp.text
    assert resp.json()["stop"] == 95.0
    assert _stored(session, "NVDA").stop == 95.0


def test_patch_returns_the_full_position_shape():
    """Same shape as GET, so a caller can swap its local copy wholesale."""
    session = _session(*ONE_ACTIVE)
    client = _client(session)

    patched = client.patch("/api/positions/NVDA", json={"stop": 95.0}).json()
    fetched = client.get("/api/positions/NVDA").json()

    assert set(patched) == set(fetched)
    assert patched == fetched


def test_omitted_fields_survive_over_http():
    session = _session(*ONE_ACTIVE)
    client = _client(session)
    client.patch(
        "/api/positions/NVDA", json={"stop": 90.0, "target1": 120.0, "target2": 150.0}
    )

    body = client.patch("/api/positions/NVDA", json={"stop": 95.0}).json()

    assert body["stop"] == 95.0
    assert body["target1"] == 120.0
    assert body["target2"] == 150.0


def test_explicit_null_clears_over_http():
    """The whole reason the route cannot just forward all three fields.

    A body of {"stop": null} has to reach the service as "stop was provided,
    and its value is None" -- not as "stop was not provided".
    """
    session = _session(*ONE_ACTIVE)
    client = _client(session)
    client.patch(
        "/api/positions/NVDA", json={"stop": 90.0, "target1": 120.0, "target2": 150.0}
    )

    body = client.patch("/api/positions/NVDA", json={"stop": None}).json()

    assert body["stop"] is None
    assert body["target1"] == 120.0
    assert body["target2"] == 150.0
    assert _stored(session, "NVDA").stop is None


def test_empty_body_changes_nothing():
    session = _session(*ONE_ACTIVE)
    client = _client(session)
    client.patch(
        "/api/positions/NVDA", json={"stop": 90.0, "target1": 120.0, "target2": 150.0}
    )

    body = client.patch("/api/positions/NVDA", json={}).json()

    assert (body["stop"], body["target1"], body["target2"]) == (90.0, 120.0, 150.0)


def test_zero_is_stored_not_treated_as_unset():
    session = _session(*ONE_ACTIVE)
    client = _client(session)

    body = client.patch("/api/positions/NVDA", json={"stop": 0}).json()

    assert body["stop"] == 0
    assert body["stop"] is not None
    assert _stored(session, "NVDA").stop == 0


@pytest.mark.parametrize("bad", [-1.0, "NaN", "Infinity", "-Infinity"])
def test_invalid_values_return_400_not_422(bad):
    """400, not 422: the validation lives in the service, not in a Pydantic
    constraint that would reject before the handler runs."""
    session = _session(*ONE_ACTIVE)
    client = _client(session)
    client.patch("/api/positions/NVDA", json={"stop": 90.0})

    resp = client.patch(
        "/api/positions/NVDA",
        content=f'{{"stop": {bad}}}' if bad != -1.0 else '{"stop": -1.0}',
        headers={"Content-Type": "application/json"},
    )

    assert resp.status_code != 422, resp.text
    assert resp.status_code == 400, resp.text
    assert _stored(session, "NVDA").stop == 90.0


def test_one_invalid_field_rejects_the_whole_request():
    session = _session(*ONE_ACTIVE)
    client = _client(session)

    resp = client.patch("/api/positions/NVDA", json={"stop": 95.0, "target1": -1.0})

    assert resp.status_code == 400, resp.text
    lot = _stored(session, "NVDA")
    assert lot.stop is None
    assert lot.target1 is None


def test_ambiguous_ticker_returns_400_and_changes_nothing():
    session = _session(
        ("Chase", "KWEB", LotStatus.active),
        ("Fidelity", "KWEB", LotStatus.active),
    )
    client = _client(session)

    resp = client.patch("/api/positions/KWEB", json={"stop": 95.0})

    assert resp.status_code == 400, resp.text
    detail = resp.json()["detail"]
    assert "Chase" in detail
    assert "Fidelity" in detail
    assert all(lot.stop is None for lot in session.exec(select(Lot)).all())


def test_account_disambiguates():
    session = _session(
        ("Chase", "KWEB", LotStatus.active),
        ("Fidelity", "KWEB", LotStatus.active),
    )
    client = _client(session)

    resp = client.patch("/api/positions/KWEB", json={"stop": 95.0, "account": "Fidelity"})

    assert resp.status_code == 200, resp.text
    assert resp.json()["account"] == "Fidelity"
    by_account = {
        session.exec(select(Account).where(Account.id == lot.account_id)).one().name: lot.stop
        for lot in session.exec(select(Lot)).all()
    }
    assert by_account == {"Fidelity": 95.0, "Chase": None}


def test_closed_only_ticker_returns_404():
    session = _session(("Chase", "OLDPOS", LotStatus.closed))
    client = _client(session)

    resp = client.patch("/api/positions/OLDPOS", json={"stop": 95.0})

    assert resp.status_code == 404, resp.text
    assert _stored(session, "OLDPOS").stop is None


def test_unknown_ticker_returns_404():
    session = _session(*ONE_ACTIVE)
    client = _client(session)
    assert client.patch("/api/positions/AAPL", json={"stop": 95.0}).status_code == 404


def test_without_token_returns_401_and_changes_nothing():
    session = _session(*ONE_ACTIVE)
    client = _client(session, authenticated=False)

    resp = client.patch("/api/positions/NVDA", json={"stop": 95.0})

    assert resp.status_code == 401, resp.text
    assert _stored(session, "NVDA").stop is None


def test_with_invalid_token_returns_401_and_changes_nothing():
    session = _session(*ONE_ACTIVE)
    client = _client(session, authenticated=False)

    resp = client.patch(
        "/api/positions/NVDA",
        json={"stop": 95.0},
        headers={"Authorization": f"Bearer {_forged_token()}"},
    )

    assert resp.status_code == 401, resp.text
    assert _stored(session, "NVDA").stop is None


def test_change_is_visible_on_a_subsequent_get():
    session = _session(*ONE_ACTIVE)
    client = _client(session)
    client.patch("/api/positions/NVDA", json={"stop": 95.0, "target1": 180.0})

    body = client.get("/api/positions/NVDA").json()

    assert body["stop"] == 95.0
    assert body["target1"] == 180.0


def test_tool_description_documents_the_partial_update_rule():
    """D3 -- this text is the only thing standing between a well-meaning
    model and silently wiping the caller's other targets.

    The server can tell "omitted" from "null", but nothing stops a caller
    from volunteering all three fields. The description is the guardrail, so
    it is asserted like any other behaviour.
    """
    schema = app.openapi()
    description = schema["paths"]["/api/positions/{ticker}"]["patch"].get("description", "")
    lowered = description.lower()
    assert "null" in lowered, description
    assert "omit" in lowered or "only" in lowered, description


@pytest.mark.parametrize("typo", ["stpo", "target", "Stop"])
def test_unknown_field_is_rejected_rather_than_ignored(typo):
    """A typo must not read as success.

    Pydantic ignores unknown fields by default, and the handler only reads
    the three it knows about -- so without extra="forbid" a misspelled key
    produces 200 OK and changes nothing. Over MCP that is the worst possible
    outcome: the model sees success and never retries.
    """
    session = _session(*ONE_ACTIVE)
    client = _client(session)

    resp = client.patch("/api/positions/NVDA", json={typo: 95.0})

    assert resp.status_code != 200, (
        f"{typo!r} was accepted silently; the caller would believe it worked"
    )
    assert _stored(session, "NVDA").stop is None


def test_known_field_alongside_unknown_is_still_rejected():
    """All-or-nothing: a valid field does not rescue a malformed request."""
    session = _session(*ONE_ACTIVE)
    client = _client(session)

    resp = client.patch("/api/positions/NVDA", json={"stop": 95.0, "stpo": 90.0})

    assert resp.status_code != 200, resp.text
    assert _stored(session, "NVDA").stop is None


# --- order state over HTTP ----------------------------------------------


def test_a_level_and_its_state_and_the_date_cross_the_wire():
    """Service-level assertions cannot see the request model. A field the
    service accepts is still absent from the API until the model declares
    it, and every test that calls the service directly stays green."""
    session = _session(("Chase", "NVDA", LotStatus.active))
    client = _client(session)

    response = client.patch(
        "/api/positions/NVDA",
        json={"stop": 23.0, "stop_order": "live", "order_as_of": "2026-10-17"},
    )

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["stop"] == 23.0
    assert body["stop_order"] == "live"
    assert body["order_as_of"] == "2026-10-17"


def test_an_unrecognised_state_is_four_hundred_not_four_twenty_two():
    """400, explicitly not 422. A stricter annotation would let Pydantic
    reject before the handler runs and answer 422 -- which means a
    malformed request, not a bad value, and this is a bad value."""
    session = _session(("Chase", "NVDA", LotStatus.active))
    client = _client(session)

    response = client.patch(
        "/api/positions/NVDA", json={"stop": 23.0, "stop_order": "resting"}
    )

    assert response.status_code == 400, response.text
    assert response.status_code != 422
    assert _stored(session, "NVDA").stop is None


def test_an_unreadable_order_date_is_four_hundred():
    session = _session(("Chase", "NVDA", LotStatus.active))
    client = _client(session)

    response = client.patch(
        "/api/positions/NVDA", json={"stop": 23.0, "order_as_of": "not-a-date"}
    )

    assert response.status_code == 400, response.text
    assert response.status_code != 422
    assert _stored(session, "NVDA").stop is None


def test_one_bad_field_rejects_the_whole_request():
    session = _session(("Chase", "NVDA", LotStatus.active))
    client = _client(session)

    response = client.patch(
        "/api/positions/NVDA", json={"stop": 23.0, "target1_order": "resting"}
    )

    assert response.status_code == 400, response.text
    # `stop` ALSO unwritten -- a partial apply is the thing being ruled out.
    assert _stored(session, "NVDA").stop is None


def test_a_non_string_state_is_four_hundred_not_four_twenty_two():
    """The existing 422 assertions only fed STRING bad values, so they say
    nothing about an integer. Declaring these fields as str hands the type
    error to Pydantic, which answers 422 with its own error shape -- and
    the whole reason this API answers 400 is to give a readable message a
    caller can act on."""
    session = _session(("Chase", "NVDA", LotStatus.active))
    client = _client(session)

    for value in (1, ["live"], True):
        response = client.patch(
            "/api/positions/NVDA", json={"stop": 23.0, "stop_order": value}
        )

        assert response.status_code == 400, (value, response.text)
        assert _stored(session, "NVDA").stop is None


def test_a_non_string_order_date_is_four_hundred():
    session = _session(("Chase", "NVDA", LotStatus.active))
    client = _client(session)

    response = client.patch(
        "/api/positions/NVDA", json={"stop": 23.0, "order_as_of": 20261017}
    )

    assert response.status_code == 400, response.text
    assert _stored(session, "NVDA").stop is None


def test_a_compact_date_is_refused_rather_than_guessed():
    """`date.fromisoformat` takes "20261017". The documented format is
    YYYY-MM-DD, and accepting a second spelling silently means two
    callers can disagree about what the API takes."""
    session = _session(("Chase", "NVDA", LotStatus.active))
    client = _client(session)

    response = client.patch(
        "/api/positions/NVDA", json={"stop": 23.0, "order_as_of": "20261017"}
    )

    assert response.status_code == 400, response.text


def test_a_state_for_a_level_that_has_none_says_so():
    """Not "while target2 is being cleared" -- nothing is being cleared.
    A message that describes an action the caller did not take sends them
    looking for it."""
    session = _session(("Chase", "NVDA", LotStatus.active))
    client = _client(session)

    response = client.patch("/api/positions/NVDA", json={"target2_order": "live"})

    assert response.status_code == 400, response.text
    assert "cleared" not in response.json()["detail"]
