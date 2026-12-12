"""The read path reads the prices table and nothing else.

These tests used to mock yfinance, because get_price fetched live. It no
longer does: prices are written by the scheduled fetch path and read from
the database here, so a missing row means "no quote" rather than "go ask
the internet".
"""

import ast
from datetime import date
from pathlib import Path
from unittest.mock import patch

from sqlmodel import Session, SQLModel, create_engine

from app import pricing
from app.pricing import get_price
from app.services.prices import upsert_prices


def _session() -> Session:
    engine = create_engine("sqlite://")
    SQLModel.metadata.create_all(engine)
    return Session(engine)


def test_get_price_reads_the_stored_price():
    session = _session()
    upsert_prices(session, [("NVDA", date(2026, 8, 10), 150.0)])

    quote = get_price(session, "NVDA")
    assert quote is not None
    assert quote.price == 150.0
    assert quote.as_of_date == date(2026, 8, 10)


def test_get_price_returns_the_most_recent_row():
    session = _session()
    upsert_prices(
        session,
        [("NVDA", date(2026, 8, 8), 100.0), ("NVDA", date(2026, 8, 10), 150.0)],
    )

    quote = get_price(session, "NVDA")
    assert quote.price == 150.0


def test_get_price_returns_none_when_ticker_has_no_rows():
    """No row means no quote -- never a zero, never a live fallback fetch."""
    session = _session()
    assert get_price(session, "AVGO") is None


def test_read_path_does_not_depend_on_yfinance_or_the_fetcher():
    """Structural guard; the behavioural one below is not sufficient alone.

    `patch("app.pricing.yf")` only intercepts module-attribute access. A
    `from yfinance import ...` would bind at import time and sail straight
    past the patch, so assert the dependency simply is not in the import
    graph -- of the read path modules, and of the fetching module they must
    not reach.
    """
    for module in (pricing, __import__("app.services.positions", fromlist=["x"])):
        tree = ast.parse(Path(module.__file__).read_text(encoding="utf-8"))
        imported: set[str] = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                imported.update(alias.name for alias in node.names)
            elif isinstance(node, ast.ImportFrom) and node.module:
                imported.add(node.module)

        assert not any(m == "yfinance" or m.startswith("yfinance.") for m in imported), (
            module.__name__,
            imported,
        )
        assert not any(m.endswith("market_data") for m in imported), (
            module.__name__,
            imported,
        )


def test_get_price_makes_no_network_call():
    session = _session()
    upsert_prices(session, [("NVDA", date(2026, 8, 10), 150.0)])

    def _explode(*args, **kwargs):
        raise AssertionError("the read path must not reach out for prices")

    with patch("yfinance.Ticker", side_effect=_explode) as spy:
        assert get_price(session, "NVDA").price == 150.0
    assert spy.call_count == 0
