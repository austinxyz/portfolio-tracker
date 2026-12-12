"""How many round trips one positions request costs.

Counting queries rather than timing anything: against the local sqlite used
by the tests an N+1 is free, and against docker on localhost it is nearly
free. The cost only appears in production, where every statement is a
network round trip to a hosted database — which is exactly where nobody is
running a profiler.

So the assertion is on the shape, not the speed.
"""

from datetime import date

import pytest
from sqlalchemy import event
from sqlmodel import Session, SQLModel, create_engine, select
from sqlalchemy.pool import StaticPool

from app.market_calendar import market_today
from app.models import Account, Lot, LotStatus, TaxType
from app.services.portfolio import get_portfolio_summary
from app.services.positions import list_positions
from app.services.prices import upsert_prices

TICKERS = [f"TK{i:02d}" for i in range(20)]


@pytest.fixture
def session():
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    SQLModel.metadata.create_all(engine)
    s = Session(engine)
    account = Account(user_id="u1", name="Chase", tax_type=TaxType.taxable)
    s.add(account)
    s.commit()
    s.refresh(account)
    for t in TICKERS:
        s.add(
            Lot(
                user_id="u1",
                account_id=account.id,
                ticker=t,
                current_shares=10,
                avg_cost=100.0, avg_cost_source="markdown",
                status=LotStatus.active,
            )
        )
    s.commit()
    # Two rows for each ticker: the newest must win, and a batched lookup
    # that forgets to pick the newest would still return "a" price.
    upsert_prices(s, [(t, date(2026, 1, 1), 50.0) for t in TICKERS])
    upsert_prices(s, [(t, market_today(), 150.0) for t in TICKERS])
    yield s
    s.close()


def count_selects(session: Session, fn) -> tuple[int, object]:
    n = 0

    def before(conn, cursor, statement, params, context, executemany):
        nonlocal n
        if statement.lstrip().upper().startswith("SELECT"):
            n += 1

    engine = session.get_bind()
    event.listen(engine, "before_cursor_execute", before)
    try:
        result = fn()
    finally:
        event.remove(engine, "before_cursor_execute", before)
    return n, result


def test_listing_positions_does_not_query_once_per_lot(session):
    n, positions = count_selects(session, lambda: list_positions(session, user_id="u1"))
    assert len(positions) == 20
    # One for the lots/accounts join, one for the latest prices, one to
    # resolve the day pair and one for the previous day's prices. The exact
    # ceiling matters less than that it does not grow with the number of
    # lots -- which the test below asserts directly.
    assert n <= 5, f"{n} SELECTs for 20 lots -- still one per lot"


def test_the_summary_does_not_either(session):
    n, summary = count_selects(
        session, lambda: get_portfolio_summary(session, user_id="u1")
    )
    assert summary.total_market_value == pytest.approx(20 * 10 * 150.0)
    # The summary calls list_positions and then resolves the day pair once
    # more of its own. As above, the ceiling is the weaker assertion; the
    # one below is the one that survives.
    assert n <= 7, f"{n} SELECTs for 20 lots"


def test_batching_still_picks_the_newest_price_per_ticker(session):
    positions = list_positions(session, user_id="u1")
    assert {p.price for p in positions} == {150.0}
    assert {p.price_as_of for p in positions} == {market_today()}


def test_a_ticker_with_no_row_at_all_is_still_none(session):
    session.add(
        Lot(
            user_id="u1",
            account_id=session.exec(
                __import__("sqlmodel").select(Account)
            ).first().id,
            ticker="NOQUOTE",
            current_shares=5,
            avg_cost=10.0, avg_cost_source="markdown",
            status=LotStatus.active,
        )
    )
    session.commit()
    positions = list_positions(session, user_id="u1")
    noquote = next(p for p in positions if p.ticker == "NOQUOTE")
    assert noquote.price is None
    assert noquote.market_value is None
    assert noquote.price_as_of is None


def _seed_lots(session: Session, tickers: list[str]) -> None:
    account = session.exec(select(Account)).first()
    for t in tickers:
        session.add(
            Lot(user_id="u1", account_id=account.id, ticker=t,
                current_shares=10, avg_cost=100.0, avg_cost_source="markdown", status=LotStatus.active)
        )
    session.commit()
    upsert_prices(session, [(t, date(2026, 1, 1), 50.0) for t in tickers])
    upsert_prices(session, [(t, market_today(), 150.0) for t in tickers])


def test_the_statement_count_does_not_grow_with_the_number_of_lots(session):
    """The assertion that survives new features.

    A fixed ceiling has to be raised every time a batched lookup is added,
    and raising it is indistinguishable from letting an N+1 in. Comparing
    two lot counts asks the question the ceiling was standing in for.
    """
    twenty, _ = count_selects(session, lambda: list_positions(session, user_id="u1"))

    _seed_lots(session, [f"XT{i:02d}" for i in range(20)])
    forty, positions = count_selects(
        session, lambda: list_positions(session, user_id="u1")
    )

    assert len(positions) == 40
    assert forty == twenty, (
        f"{twenty} SELECTs for 20 lots but {forty} for 40 -- the cost is "
        "growing with the number of lots"
    )


def test_the_summary_count_does_not_grow_either(session):
    twenty, _ = count_selects(
        session, lambda: get_portfolio_summary(session, user_id="u1")
    )

    _seed_lots(session, [f"YT{i:02d}" for i in range(20)])
    forty, summary = count_selects(
        session, lambda: get_portfolio_summary(session, user_id="u1")
    )

    assert summary.total_market_value == pytest.approx(40 * 10 * 150.0)
    assert forty == twenty, (
        f"{twenty} SELECTs for 20 lots but {forty} for 40 in the summary"
    )
