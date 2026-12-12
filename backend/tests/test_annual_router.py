"""GET /api/portfolio/annual.

Its own endpoint rather than a section bolted onto /summary, because this
one has a failing path that summary does not: a lot held at the start of the
year with no baseline row refuses to answer. Folded together, one absent
baseline would take down the market-value, cost and unrealised cards, which
have nothing to do with the year-start mark.

Every assertion here reads the body. A test that only checks the status code
is blind to an entire class of defect -- this repo shipped a GET whose rows
were all `{id, shares}` because a local class silently shadowed the imported
response model, and 200 OK was returned throughout.
"""

from datetime import date

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, SQLModel, create_engine

from app.auth import get_current_user_id
from app.db import get_session
from app.main import app
from app.models import (
    Account,
    AnnualBaseline,
    Lot,
    LotStatus,
    Price,
    TaxType,
    Trade,
    TradeAction,
)

USER = "user-under-test"
JAN1 = date(2026, 1, 1)


@pytest.fixture(autouse=True)
def _clear_overrides():
    # app.dependency_overrides is a dict on the shared app and leaks across
    # test files -- an override installed here once authenticated another
    # module's deliberately token-less request and turned its expected 401
    # into a 200.
    yield
    app.dependency_overrides.clear()


@pytest.fixture()
def client():
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    SQLModel.metadata.create_all(engine)
    session = Session(engine)
    # One instance, not a factory: a factory hands every request a fresh
    # empty database, and the failures point at business logic.
    app.dependency_overrides[get_session] = lambda: session
    app.dependency_overrides[get_current_user_id] = lambda: USER
    yield TestClient(app), session
    session.close()


def _seed(session, *, taxable=True, with_baseline=True):
    acct = Account(user_id=USER, name="E*TRADE",
                   tax_type=TaxType.taxable if taxable else TaxType.tax_free)
    session.add(acct)
    session.commit()
    session.refresh(acct)
    lot = Lot(user_id=USER, account_id=acct.id, ticker="AAA",
              opening_shares=100, opening_cost_per_share=20.0, opening_date=JAN1,
              current_shares=60, avg_cost=20.0, avg_cost_source="markdown")
    session.add(lot)
    session.commit()
    session.refresh(lot)
    if with_baseline:
        session.add(AnnualBaseline(user_id=USER, lot_id=lot.id, as_of_date=JAN1,
                                   shares=100, price_per_share=20.0,
                                   source="jan1_statement"))
    session.add(Trade(lot_id=lot.id, action=TradeAction.sell, shares=40, price=30.0,
                      trade_date=date(2026, 3, 1), cost_basis_per_share=20.0,
                      cost_basis_source="replayed"))
    session.add(Price(ticker="AAA", as_of_date=date(2026, 8, 13), price=35.0))
    session.commit()
    return lot


def test_the_body_carries_the_year_figures(client):
    c, session = client
    _seed(session)
    r = c.get("/api/portfolio/annual")
    assert r.status_code == 200
    body = r.json()
    assert body["realized"] == pytest.approx(400.0)
    assert body["unrealized"] == pytest.approx(60 * 15.0)
    assert body["total"] == pytest.approx(400.0 + 900.0)
    assert body["starting_value"] == pytest.approx(2000.0)


def test_the_body_carries_the_taxable_slice_and_both_counts(client):
    c, session = client
    _seed(session)
    body = c.get("/api/portfolio/annual").json()
    assert body["taxable_realized"] == pytest.approx(400.0)
    assert body["taxable_non_acquisition_basis"] == 1
    assert body["taxable_sales_without_basis"] == 0


def test_the_body_has_no_rate_of_return(client):
    # Deliberate: with no cash account, net contributions are unknowable and
    # every computable denominator is wrong in a way that reads as right.
    c, session = client
    _seed(session)
    body = c.get("/api/portfolio/annual").json()
    assert not any(k for k in body if "pct" in k or "percent" in k or "rate" in k)
    assert "starting_value" in body


def test_a_lot_held_at_the_start_with_no_baseline_is_refused_by_name(client):
    # Answering with that lot treated as zero would count its whole year of
    # appreciation as gain, and the number would look ordinary.
    c, session = client
    _seed(session, with_baseline=False)
    r = c.get("/api/portfolio/annual")
    assert r.status_code == 409
    detail = r.json()["detail"]
    assert "AAA" in detail and "E*TRADE" in detail


def test_the_endpoint_requires_authentication(client):
    c, session = client
    _seed(session)
    app.dependency_overrides.pop(get_current_user_id, None)
    assert c.get("/api/portfolio/annual").status_code == 401


def test_the_summary_endpoint_still_answers_when_a_baseline_is_missing(client):
    # The reason this is a separate endpoint. One absent baseline must not
    # take down three cards that have nothing to do with the year-start mark.
    c, session = client
    _seed(session, with_baseline=False)
    assert c.get("/api/portfolio/annual").status_code == 409
    assert c.get("/api/portfolio/summary").status_code == 200


def test_the_body_carries_the_flows_and_the_reconciliation_terms(client):
    """Seven new keys, asserted on the BODY.

    `response_model` is the dataclass itself today, so these arrive without
    anyone wiring them -- which is exactly why the assertion is worth
    having. A field the service computes and the response model forgets is
    invisible to every service-level test, and this repository has shipped
    that twice: a local class shadowing the imported response model (200 OK
    on rows that were all `{id, shares}`), and a field added to a service
    while the response model went unchanged.

    Probed by narrowing the endpoint's response_model to the older field
    set: these keys vanish from the body and only this test notices.
    """
    c, session = client
    _seed(session)

    r = c.get("/api/portfolio/annual")

    assert r.status_code == 200
    body = r.json()
    # The displayed half: over every lot. One sale of 40 at 30, no buys.
    assert body["flow_cash"] == pytest.approx(-40 * 30.0)
    assert body["flow_vested"] == 0.0
    assert body["flow_net"] == pytest.approx(body["flow_cash"] + body["flow_vested"])
    # The reconciliation half: never rendered, and here nothing is excluded.
    assert body["reconcile_excluded"] == 0
    assert body["reconcile_start"] == pytest.approx(100 * 20.0)
    assert body["reconcile_flow"] == pytest.approx(body["flow_net"])
    assert body["reconcile_ledger"] == pytest.approx(body["total"])


def test_the_identity_closes_over_the_response_body_alone(client):
    """The residual, computed the way the page will compute it.

    Every input comes from this one response except the end market value,
    which the page takes from /summary. Asserting it here as well would
    prove nothing about the page -- but asserting that the response carries
    everything ELSE the subtraction needs is worth pinning, because a field
    dropped from the body turns the page's residual into NaN rather than
    into an error.
    """
    c, session = client
    _seed(session)

    body = c.get("/api/portfolio/annual").json()

    end = 60 * 35.0  # 60 shares left, marked at 35
    residual = (
        end - body["reconcile_start"] - body["reconcile_flow"]
    ) - body["reconcile_ledger"]
    assert residual == pytest.approx(0.0)


def test_the_body_carries_both_group_cuts(client):
    """Asserted on the BODY.

    `response_model` is the dataclass itself today, so these arrive without
    anyone wiring them -- which is exactly why the assertion is worth
    having. A field the service computes and the response model forgets is
    invisible to every service-level test, and this repository has shipped
    that twice.

    Probed by narrowing the endpoint's response_model to the previous field
    set: these keys vanish and only this test notices.
    """
    c, session = client
    _seed(session)

    r = c.get("/api/portfolio/annual")

    assert r.status_code == 200, r.text
    body = r.json()
    assert [g["name"] for g in body["by_account"]] == ["E*TRADE"]
    # One lot, ticker AAA, with no row in ticker_buckets.
    assert [g["name"] for g in body["by_bucket"]] == ["unclassified"]
    # Keyed by NAME -- this API hands out no account UUIDs.
    assert "id" not in body["by_account"][0]
    assert body["by_account"][0]["total"] == pytest.approx(body["total"])
    assert body["by_bucket"][0]["total"] == pytest.approx(body["total"])
