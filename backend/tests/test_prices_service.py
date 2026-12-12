from datetime import date

from sqlmodel import Session, SQLModel, create_engine, select

from app.models import Price
from app.services.prices import get_latest_price, upsert_prices


def _session() -> Session:
    engine = create_engine("sqlite://")
    SQLModel.metadata.create_all(engine)
    return Session(engine)


def test_price_row_has_no_user_id():
    """Prices are public data, not anyone's holding.

    A closing price for NVDA is the same fact for every user; carrying a
    user_id would store it N times and allow the copies to disagree.
    """
    session = _session()
    session.add(Price(ticker="NVDA", as_of_date=date(2026, 8, 10), price=150.0))
    session.commit()

    row = session.exec(select(Price)).one()
    assert row.ticker == "NVDA"
    assert row.as_of_date == date(2026, 8, 10)
    assert row.price == 150.0
    assert row.created_at is not None
    assert not hasattr(row, "user_id")


def test_upsert_prices_writes_a_row():
    session = _session()
    written = upsert_prices(session, [("NVDA", date(2026, 8, 10), 150.0)])
    assert written == 1

    row = session.exec(select(Price)).one()
    assert row.ticker == "NVDA"
    assert row.price == 150.0


def test_rewriting_the_same_day_overwrites_instead_of_appending():
    """Re-running a fetch for the same day must not append a second row.

    The scheduled job may run more than once a day, and a manual refresh can
    land on a day already fetched. Without upsert semantics the table would
    accumulate duplicates and "the latest price" would become ambiguous.
    """
    session = _session()
    upsert_prices(session, [("NVDA", date(2026, 8, 10), 100.0)])
    upsert_prices(session, [("NVDA", date(2026, 8, 10), 120.0)])

    rows = session.exec(select(Price)).all()
    assert len(rows) == 1
    assert rows[0].price == 120.0


def test_different_days_are_separate_rows():
    session = _session()
    upsert_prices(session, [("NVDA", date(2026, 8, 10), 100.0)])
    upsert_prices(session, [("NVDA", date(2026, 8, 11), 120.0)])

    rows = session.exec(select(Price).order_by(Price.as_of_date)).all()
    assert [(r.as_of_date, r.price) for r in rows] == [
        (date(2026, 8, 10), 100.0),
        (date(2026, 8, 11), 120.0),
    ]


def test_get_latest_price_returns_the_most_recent_row():
    session = _session()
    upsert_prices(
        session,
        [
            ("NVDA", date(2026, 8, 8), 100.0),
            ("NVDA", date(2026, 8, 10), 150.0),
            ("NVDA", date(2026, 8, 9), 110.0),
        ],
    )

    latest = get_latest_price(session, "NVDA")
    assert latest is not None
    assert latest.price == 150.0
    assert latest.as_of_date == date(2026, 8, 10)


def test_get_latest_price_returns_none_when_ticker_absent():
    """Absent means no quote -- never a zero, never a fallback fetch."""
    session = _session()
    assert get_latest_price(session, "AVGO") is None


# --- the window refresh ---------------------------------------------------
#
# refresh_prices used to take one point and file it under the run date.
# It now takes a window, writes one row per trading day, and reads the day
# off the bar. These tests mock the fetch; nothing here touches the network.

from unittest.mock import patch

import pytest

from app.models import Account, Lot, LotStatus, TaxType
from app.services.prices import record_prices, refresh_prices

USER = "user-under-test"


def _lot(session, ticker="NVDA", status=LotStatus.active):
    acct = session.exec(select(Account)).first()
    if acct is None:
        acct = Account(user_id=USER, name="Chase", tax_type=TaxType.taxable)
        session.add(acct)
        session.commit()
        session.refresh(acct)
    lot = Lot(user_id=USER, account_id=acct.id, ticker=ticker,
              current_shares=10, avg_cost=1.0, avg_cost_source="markdown", status=status)
    session.add(lot)
    session.commit()
    return lot


def _closes(rows):
    """Stub for market_data.fetch_closes: returns (ticker, date, price) rows."""
    return lambda tickers, start, end, **kw: [
        r for r in rows if start <= r[1] <= end and r[0] in set(tickers)
    ]


def test_refresh_writes_one_row_per_trading_day_in_the_window():
    session = _session()
    _lot(session)
    rows = [("NVDA", date(2026, 8, d), 100.0 + d) for d in (11, 12, 13, 14)]

    with patch("app.services.prices.fetch_closes", side_effect=_closes(rows)):
        out = refresh_prices(session, start=date(2026, 8, 11), end=date(2026, 8, 14))

    stored = session.exec(select(Price)).all()
    assert sorted(p.as_of_date for p in stored) == [
        date(2026, 8, 11), date(2026, 8, 12),
        date(2026, 8, 13), date(2026, 8, 14),
    ]
    assert out.trading_days == 4
    assert out.fetched == ["NVDA"]


def test_refresh_does_not_file_rows_under_the_run_date():
    # The failure this whole change exists to stop: a row dated by the clock
    # rather than by the bar. Also catches a timezone slip, which would move
    # every date by one.
    session = _session()
    _lot(session)
    rows = [("NVDA", date(2026, 8, 11), 100.0), ("NVDA", date(2026, 8, 12), 101.0)]

    with patch("app.services.prices.fetch_closes", side_effect=_closes(rows)), \
         patch("app.services.prices.market_today", return_value=date(2026, 8, 14)):
        refresh_prices(session, start=date(2026, 8, 11), end=date(2026, 8, 12))

    got = sorted(p.as_of_date for p in session.exec(select(Price)).all())
    assert got == [date(2026, 8, 11), date(2026, 8, 12)]
    assert date(2026, 8, 14) not in got


def test_refresh_fills_a_gap_left_by_a_day_nobody_ran():
    # Missing a day is not a permanent hole: the next call re-fetches the
    # whole window, so the gap closes by itself.
    session = _session()
    _lot(session)
    upsert_prices(session, [("NVDA", date(2026, 8, 13), 102.0)])

    rows = [("NVDA", date(2026, 8, 12), 101.0), ("NVDA", date(2026, 8, 13), 102.0)]
    with patch("app.services.prices.fetch_closes", side_effect=_closes(rows)):
        refresh_prices(session, start=date(2026, 8, 12), end=date(2026, 8, 13))

    stored = {p.as_of_date: p.price for p in session.exec(select(Price)).all()}
    assert stored == {date(2026, 8, 12): 101.0, date(2026, 8, 13): 102.0}


def test_refresh_accepts_a_window_with_no_row_for_today():
    # Before the opening bell there is no bar for today, so there is no row.
    # The old live-quote fetch always produced one, which is why this needs
    # saying out loud.
    session = _session()
    _lot(session)
    rows = [("NVDA", date(2026, 8, 13), 102.0)]

    with patch("app.services.prices.fetch_closes", side_effect=_closes(rows)), \
         patch("app.services.prices.market_today", return_value=date(2026, 8, 14)):
        refresh_prices(session, start=date(2026, 8, 12), end=date(2026, 8, 14))

    latest = get_latest_price(session, "NVDA")
    assert latest is not None
    assert latest.as_of_date == date(2026, 8, 13)


def test_the_two_write_channels_are_distinguishable():
    # Only asserting "a source is present" would pass with both channels
    # writing the same value, which would make the column prove nothing.
    session = _session()
    _lot(session)
    rows = [("NVDA", date(2026, 8, 11), 100.0)]

    with patch("app.services.prices.fetch_closes", side_effect=_closes(rows)):
        refresh_prices(session, start=date(2026, 8, 11), end=date(2026, 8, 11))
    record_prices(session, [("NVDA", "2026-08-12", 101.0)])

    by_date = {p.as_of_date: p.price_source for p in session.exec(select(Price)).all()}
    assert by_date[date(2026, 8, 11)] == "history"
    assert by_date[date(2026, 8, 12)] == "manual"
    assert by_date[date(2026, 8, 11)] != by_date[date(2026, 8, 12)]


def test_refresh_only_asks_for_tickers_on_active_lots():
    session = _session()
    _lot(session, "NVDA", LotStatus.active)
    _lot(session, "INTC", LotStatus.closed)
    seen = {}

    def _capture(tickers, start, end, **kw):
        seen["tickers"] = sorted(tickers)
        return []

    with patch("app.services.prices.fetch_closes", side_effect=_capture):
        refresh_prices(session, start=date(2026, 8, 11), end=date(2026, 8, 11))

    assert seen["tickers"] == ["NVDA"]


def test_refresh_defaults_to_a_thirty_day_window_ending_today():
    session = _session()
    _lot(session)
    seen = {}

    def _capture(tickers, start, end, **kw):
        seen["start"], seen["end"] = start, end
        return []

    with patch("app.services.prices.fetch_closes", side_effect=_capture), \
         patch("app.services.prices.market_today", return_value=date(2026, 8, 14)):
        refresh_prices(session)

    assert seen["end"] == date(2026, 8, 14)
    assert seen["start"] == date(2026, 7, 15)  # 30 days back


# --- which two days "today" compares -------------------------------------
#
# One implementation, used by positions, accounts and the portfolio summary
# alike. Two copies of this rule would disagree the moment a new trading day
# lands between two requests, and this repository has twice shipped one rule
# twice and watched the copies answer differently.
#
# "The previous trading day" is THE PREVIOUS ROW, never a calendar
# subtraction. 16a made every stored date a real trading day, so weekends and
# holidays need no handling here -- there is simply no row for them.

from app.services.prices import resolve_day_pair


def test_the_pair_is_the_two_newest_trading_days():
    session = _session()
    for day, price in [(11, 100.0), (12, 101.0), (13, 102.0)]:
        upsert_prices(session, [("NVDA", date(2026, 8, day), price)])

    pair = resolve_day_pair(session)

    assert pair == (date(2026, 8, 13), date(2026, 8, 12)), pair


def test_the_previous_day_crosses_a_weekend():
    # 8/7 is a Friday, 8/10 the following Monday, and the market is shut in
    # between. A calendar subtraction would answer 8/9 -- a Sunday, with no
    # row and no prices. Without a weekend in the data this test cannot tell
    # the two rules apart, because on consecutive weekdays they agree.
    session = _session()
    upsert_prices(session, [("NVDA", date(2026, 8, 7), 100.0)])
    upsert_prices(session, [("NVDA", date(2026, 8, 10), 104.0)])

    pair = resolve_day_pair(session)

    assert pair == (date(2026, 8, 10), date(2026, 8, 7)), pair


def test_one_trading_day_has_no_comparable_previous():
    session = _session()
    upsert_prices(session, [("NVDA", date(2026, 8, 14), 100.0)])

    # None, not a pair with a fabricated second element. A caller that got
    # (D, D) back would compute a day change of exactly zero for everything
    # and have no way to notice.
    assert resolve_day_pair(session) is None


def test_an_empty_price_table_has_no_pair():
    assert resolve_day_pair(_session()) is None
