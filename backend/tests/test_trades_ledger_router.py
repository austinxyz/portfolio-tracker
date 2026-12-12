"""GET /api/trades -- the ledger over HTTP.

Most of the behaviour lives in the service and is tested there. What is
only observable here is the mapping: a ValueError from the service has to
come back as 400, not 422, because 422 is what Pydantic answers on its
own and this API has a different contract for a value it dislikes. The
date tests below assert `!= 422` explicitly -- without that, a route that
typed its parameters as `date` would look just as correct.
"""

import ast
from datetime import date, datetime
from pathlib import Path

import jwt
import pytest
from fastapi.testclient import TestClient
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, SQLModel, create_engine, select

from app.auth import get_current_user_id
from app.db import get_session
from app.main import app
from app.models import Account, Lot, LotStatus, TaxType, Trade, TradeAction


@pytest.fixture(autouse=True)
def _clear_dependency_overrides():
    """dependency_overrides is a dict on the shared `app`; without this it
    leaks into whatever test file runs next."""
    yield
    app.dependency_overrides.clear()


def _session() -> Session:
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    SQLModel.metadata.create_all(engine)
    return Session(engine)


def _add_lot(session: Session, user_id: str, account_name: str, ticker: str) -> Lot:
    account = Account(user_id=user_id, name=account_name, tax_type=TaxType.taxable)
    session.add(account)
    session.commit()
    session.refresh(account)
    lot = Lot(
        user_id=user_id,
        account_id=account.id,
        ticker=ticker,
        current_shares=10,
        avg_cost=100.0, avg_cost_source="markdown",
        status=LotStatus.active,
    )
    session.add(lot)
    session.commit()
    session.refresh(lot)
    return lot


def _add_trade(
    session: Session,
    lot: Lot,
    action: str = "buy",
    shares: float = 10,
    price: float = 100.0,
    fees: float = 0.0,
    trade_date: date = date(2026, 1, 1),
    note: str | None = None,
    kind: str | None = None,
) -> Trade:
    trade = Trade(
        lot_id=lot.id,
        action=TradeAction(action),
        shares=shares,
        price=price,
        fees=fees,
        trade_date=trade_date,
        note=note,
        kind=kind,
    )
    session.add(trade)
    session.commit()
    return trade


def _client(session: Session, *, authenticated: bool = True) -> TestClient:
    # One session instance, not a factory: a `lambda: _session()` here hands
    # every request its own empty database, and the failures that produces
    # point at business logic rather than at the fixture.
    app.dependency_overrides.clear()
    app.dependency_overrides[get_session] = lambda: session
    if authenticated:
        app.dependency_overrides[get_current_user_id] = lambda: "u1"
    return TestClient(app)


def _seeded() -> Session:
    session = _session()
    lot = _add_lot(session, "u1", "Chase", "NVDA")
    _add_trade(session, lot, trade_date=date(2026, 1, 1), note="jan")
    _add_trade(session, lot, trade_date=date(2026, 3, 31), note="mar")
    return session


def _forged_token() -> str:
    return jwt.encode(
        {"sub": "u1", "aud": "authenticated"}, "not-the-real-secret", algorithm="HS256"
    )


# --- the endpoint --------------------------------------------------------


def test_get_returns_the_ledger():
    client = _client(_seeded())

    resp = client.get("/api/trades")

    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert [row["note"] for row in body] == ["mar", "jan"]


def test_rows_carry_the_computed_amounts():
    session = _session()
    lot = _add_lot(session, "u1", "Chase", "NVDA")
    _add_trade(session, lot, action="sell", shares=100, price=60.0, fees=5.0)
    client = _client(session)

    row = client.get("/api/trades").json()[0]

    assert row["ticker"] == "NVDA"
    assert row["account"] == "Chase"
    assert row["gross_amount"] == 6000.0
    assert row["net_amount"] == 5995.0
    assert "lot_id" not in row
    assert row["created_at"] is not None


def test_no_trades_returns_an_empty_list_not_404():
    session = _session()
    _add_lot(session, "u1", "Chase", "NVDA")
    client = _client(session)

    resp = client.get("/api/trades")

    assert resp.status_code == 200
    assert resp.json() == []


def test_filters_pass_through_to_the_service():
    session = _seeded()
    client = _client(session)

    assert len(client.get("/api/trades?ticker=NVDA").json()) == 2
    assert client.get("/api/trades?ticker=TSLA").json() == []
    assert client.get("/api/trades?account=NoSuchAccount").json() == []
    assert [row["note"] for row in client.get("/api/trades?from=2026-02-01").json()] == ["mar"]
    assert [row["note"] for row in client.get("/api/trades?to=2026-02-01").json()] == ["jan"]


# --- authentication ------------------------------------------------------


def test_without_token_returns_401():
    client = _client(_seeded(), authenticated=False)

    assert client.get("/api/trades").status_code == 401


def test_with_invalid_token_returns_401():
    client = _client(_seeded(), authenticated=False)

    resp = client.get(
        "/api/trades", headers={"Authorization": f"Bearer {_forged_token()}"}
    )

    assert resp.status_code == 401


# --- 400, not 422 --------------------------------------------------------


@pytest.mark.parametrize("query", ["from=not-a-date", "to=2026-13-45", "from=&to=nope"])
def test_unparseable_date_returns_400_not_422(query):
    """The assertion that matters is `!= 422`.

    Typed as `date`, these parameters would be rejected by Pydantic before
    the handler runs, and the response would be a 422 carrying Pydantic's
    error shape. That reads as "rejected" too, which is exactly why the
    test has to name the code it must not be.
    """
    client = _client(_seeded())

    resp = client.get(f"/api/trades?{query}")

    assert resp.status_code != 422, resp.text
    assert resp.status_code == 400, resp.text


def test_inverted_range_returns_400_not_an_empty_list():
    client = _client(_seeded())

    resp = client.get("/api/trades?from=2026-06-01&to=2026-01-01")

    assert resp.status_code == 400, resp.text
    assert "2026-06-01" in resp.json()["detail"]


def test_equal_bounds_are_a_valid_single_day():
    client = _client(_seeded())

    resp = client.get("/api/trades?from=2026-03-31&to=2026-03-31")

    assert resp.status_code == 200, resp.text
    assert [row["note"] for row in resp.json()] == ["mar"]


# --- the ordering caveat is part of the contract -------------------------


def test_description_says_created_at_is_insertion_order():
    """The limitation has to reach whoever reads the tool schema.

    A model deciding whether it can replay this ledger sees the
    description and nothing else; if it does not say that created_at
    records insertion rather than execution, the caveat may as well not
    exist.
    """
    description = app.openapi()["paths"]["/api/trades"]["get"].get("description", "")
    lowered = description.lower()

    assert "created_at" in lowered, description
    assert "insert" in lowered, description


# --- no external calls ---------------------------------------------------


def test_reading_the_ledger_never_touches_yfinance(monkeypatch):
    import yfinance

    def _explode(*args, **kwargs):
        raise AssertionError("the ledger must not reach for a quote")

    monkeypatch.setattr(yfinance, "Ticker", _explode)
    monkeypatch.setattr(yfinance, "download", _explode, raising=False)
    client = _client(_seeded())

    assert client.get("/api/trades").status_code == 200


def test_trades_service_does_not_import_pricing():
    """Patching module attributes cannot catch `from x import y`.

    The import already happened by then, so the name in this module still
    points at the original. Reading the import graph is the only way to
    assert the dependency is absent rather than merely unused.
    """
    source = Path("app/services/trades.py").read_text(encoding="utf-8")
    tree = ast.parse(source)

    imported: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported.update(alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            imported.add(node.module.split(".")[0])
            if node.module.startswith("app."):
                imported.add(node.module)

    assert "yfinance" not in imported, imported
    assert "app.pricing" not in imported, imported
    assert "app.market_data" not in imported, imported


# --- POST /api/trades: the request model must reject unknown fields ------
#
# TradeIn had no extra="forbid" while routers/positions.py's update model
# did. That gap is harmless until the model grows an optional field --
# then a mistyped name is dropped before the handler runs and the write
# answers 201 with the value never stored. On MCP that is the worst shape
# there is: the caller sees success and never retries.
#
# Unknown key is a STRUCTURAL error and answers 422. A value this API
# dislikes still answers 400. The two are not the same and must not be
# collapsed into one code.


def _valid_trade_body() -> dict:
    return {
        "ticker": "NVDA",
        "account": "Chase",
        "action": "buy",
        "shares": 5,
        "price": 120.0,
        "trade_date": "2026-04-01",
    }


def test_unknown_field_is_rejected_not_ignored():
    session = _session()
    _add_lot(session, "u1", "Chase", "NVDA")
    client = _client(session)

    body = _valid_trade_body()
    body["note_typo"] = "silently dropped before this change"
    resp = client.post("/api/trades", json=body)

    # Asserted as "not 201" as well as "is 422": the failure being guarded
    # against is a success, so naming it is the point.
    assert resp.status_code != 201
    assert resp.status_code == 422


def test_unknown_field_writes_nothing():
    session = _session()
    _add_lot(session, "u1", "Chase", "NVDA")
    client = _client(session)

    before = len(session.exec(select(Trade)).all())
    body = _valid_trade_body()
    body["shraes"] = 999
    client.post("/api/trades", json=body)

    after = len(session.exec(select(Trade)).all())
    assert after == before


def test_a_request_body_that_worked_before_still_works():
    # extra="forbid" is easy to over-apply: alias the wrong field, or
    # forget a defaulted one, and every existing caller starts getting 422. The
    # optional fields are the ones at risk, so they are exercised here
    # both present and absent.
    session = _session()
    _add_lot(session, "u1", "Chase", "NVDA")
    client = _client(session)

    minimal = client.post("/api/trades", json=_valid_trade_body())
    assert minimal.status_code == 201
    assert set(minimal.json()) == {"id", "shares"}

    full = _valid_trade_body()
    full["fees"] = 1.25
    full["note"] = "with the optional fields supplied"
    complete = client.post("/api/trades", json=full)
    assert complete.status_code == 201
    assert complete.json()["shares"] == 5


# --- refusing an unpriceable sale, over HTTP -----------------------------
#
# The service raises ValueError; what is only observable here is that it
# comes back as 400 and not 422. 422 is what Pydantic answers on its own,
# and this API reserves it for structural problems -- an unknown key. A
# lot with no recorded cost is a state problem, not a shape problem, so
# the check cannot live in the type system.


def _zero_cost_client():
    session = _session()
    account = Account(user_id="u1", name="Chase", tax_type=TaxType.taxable)
    session.add(account)
    session.commit()
    session.refresh(account)
    session.add(
        Lot(user_id="u1", account_id=account.id, ticker="KWEB",
            current_shares=200, avg_cost=0, avg_cost_source="markdown", status=LotStatus.active)
    )
    session.commit()
    return session, _client(session)


def _sell_body(**over) -> dict:
    body = {
        "ticker": "KWEB",
        "account": "Chase",
        "action": "sell",
        "shares": 50,
        "price": 28.11,
        "trade_date": "2026-05-18",
    }
    body.update(over)
    return body


def test_unpriceable_sale_returns_400_not_422():
    _, client = _zero_cost_client()
    resp = client.post("/api/trades", json=_sell_body())

    assert resp.status_code == 400
    assert resp.status_code != 422
    assert "cost_basis_per_share" in resp.json()["detail"]


def test_supplying_the_cost_basis_over_http_records_the_sale():
    session, client = _zero_cost_client()
    resp = client.post("/api/trades", json=_sell_body(cost_basis_per_share=22.40))

    assert resp.status_code == 201
    sold = session.exec(select(Trade)).one()
    assert sold.cost_basis_per_share == 22.40


def test_supplying_it_when_the_lot_has_a_cost_returns_400_and_changes_nothing():
    session = _session()
    _add_lot(session, "u1", "Chase", "NVDA")  # avg_cost 100.0
    client = _client(session)

    resp = client.post(
        "/api/trades",
        json=_sell_body(ticker="NVDA", shares=1, cost_basis_per_share=1.00),
    )

    assert resp.status_code == 400
    assert resp.status_code != 422
    session.rollback()
    lot = session.exec(select(Lot).where(Lot.ticker == "NVDA")).one()
    assert lot.avg_cost == 100.0


def test_the_ledger_response_body_carries_both_new_fields():
    # Asserted on the decoded HTTP body, not on TradeOut. This repo has
    # already shipped a GET whose response model was shadowed by a
    # same-named local class, so every row came back as {id, shares} with
    # a 200 and a passing route test. Only a body assertion caught it.
    session = _session()
    lot = _add_lot(session, "u1", "Chase", "NVDA")
    sold = _add_trade(session, lot, action="sell", shares=20, price=150.0, fees=10.0)
    sold.cost_basis_per_share = 60.0
    sold.cost_basis_source = "recorded"
    session.add(sold)
    _add_trade(session, lot, action="buy", shares=5, price=120.0)
    session.commit()
    client = _client(session)

    rows = client.get("/api/trades").json()
    by_action = {row["action"]: row for row in rows}

    assert by_action["sell"]["cost_basis_per_share"] == 60.0
    assert by_action["sell"]["realized_pnl"] == 1790.0
    # And null survives serialisation as null rather than becoming 0.
    assert by_action["buy"]["cost_basis_per_share"] is None
    assert by_action["buy"]["realized_pnl"] is None


# --- kind, the vest/cash distinction action cannot make -------------------


def test_the_ledger_carries_kind_for_both_a_vest_and_a_cash_buy():
    """Asserts the BODY, not the status code.

    A field the service computes and the response model forgets is invisible
    to every service-level test, and this router has already shipped exactly
    that failure once -- a local `class TradeOut` shadowing the imported one,
    200 OK on every row, and only a body assertion noticed.
    """
    session = _session()
    lot = _add_lot(session, "u1", "ETRADE", "EBAY")
    _add_trade(session, lot, trade_date=date(2026, 3, 17), note="cash")
    _add_trade(session, lot, trade_date=date(2026, 3, 18), note="vest", kind="rsu_vest")
    client = _client(session)

    resp = client.get("/api/trades")

    assert resp.status_code == 200, resp.text
    by_note = {row["note"]: row for row in resp.json()}
    assert by_note["cash"]["kind"] is None
    assert by_note["vest"]["kind"] == "rsu_vest"
