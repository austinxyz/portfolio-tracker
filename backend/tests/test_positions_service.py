from datetime import date, timedelta
from unittest.mock import patch

import pytest
from sqlmodel import Session, SQLModel, create_engine, select

from app.market_calendar import market_today
from app.models import Account, Lot, LotStatus, TaxType
from app.services.positions import list_positions, get_position
from app.services.prices import upsert_prices


def _seed_all_prices(session: Session, price: float) -> None:
    """Give every held ticker today's price.

    These tests used to patch get_price. They no longer can meaningfully:
    the price now comes from the database, so patching the lookup would
    test the mock instead of the path that actually changed.
    """
    tickers = {lot.ticker for lot in session.exec(select(Lot)).all()}
    upsert_prices(session, [(t, market_today(), price) for t in tickers])


def _seeded_session():
    engine = create_engine("sqlite://")
    SQLModel.metadata.create_all(engine)
    session = Session(engine)
    account = Account(user_id="u1", name="Chase", tax_type=TaxType.taxable)
    session.add(account)
    session.commit()
    session.refresh(account)
    lot = Lot(
        user_id="u1",
        account_id=account.id,
        ticker="NVDA",
        current_shares=10,
        avg_cost=100.0, avg_cost_source="markdown",
        status=LotStatus.active,
    )
    session.add(lot)
    session.commit()
    return session


def _multi_account_session():
    """Same ticker held in two different accounts for the same user —
    mirrors real data (KWEB/MCHI/PLTR/etc held across multiple accounts)."""
    engine = create_engine("sqlite://")
    SQLModel.metadata.create_all(engine)
    session = Session(engine)
    chase = Account(user_id="u1", name="Chase", tax_type=TaxType.taxable)
    fidelity = Account(user_id="u1", name="Fidelity", tax_type=TaxType.taxable)
    session.add(chase)
    session.add(fidelity)
    session.commit()
    session.refresh(chase)
    session.refresh(fidelity)
    session.add(Lot(user_id="u1", account_id=chase.id, ticker="KWEB",
                     current_shares=10, avg_cost=30.0, avg_cost_source="markdown", status=LotStatus.active))
    session.add(Lot(user_id="u1", account_id=fidelity.id, ticker="KWEB",
                     current_shares=5, avg_cost=25.0, avg_cost_source="markdown", status=LotStatus.active))
    session.commit()
    return session


def test_list_positions_computes_market_value_and_pnl():
    session = _seeded_session()
    _seed_all_prices(session, 150.0)
    results = list_positions(session, user_id="u1")
    assert len(results) == 1
    pos = results[0]
    assert pos.ticker == "NVDA"
    assert pos.account == "Chase"
    assert pos.cost_basis == 1000.0
    assert pos.market_value == 1500.0
    assert pos.unrealized_pnl == 500.0
    assert pos.unrealized_pnl_pct == 50.0


def test_list_positions_filters_by_status():
    session = _seeded_session()
    _seed_all_prices(session, 150.0)
    results = list_positions(session, user_id="u1", status="closed")
    assert results == []


def _session_with_active_and_closed_lots():
    engine = create_engine("sqlite://")
    SQLModel.metadata.create_all(engine)
    session = Session(engine)
    account = Account(user_id="u1", name="Chase", tax_type=TaxType.taxable)
    session.add(account)
    session.commit()
    session.refresh(account)
    session.add(Lot(user_id="u1", account_id=account.id, ticker="NVDA",
                     current_shares=10, avg_cost=100.0, avg_cost_source="markdown", status=LotStatus.active))
    session.add(Lot(user_id="u1", account_id=account.id, ticker="OLDPOS",
                     current_shares=0, avg_cost=0.0, avg_cost_source="markdown", status=LotStatus.closed))
    session.commit()
    return session


def test_list_positions_defaults_to_active_only():
    """No status arg at all must exclude closed lots by default — closed
    lots contribute nothing but still cost a yfinance lookup each."""
    session = _session_with_active_and_closed_lots()
    _seed_all_prices(session, 150.0)
    results = list_positions(session, user_id="u1")
    assert [p.ticker for p in results] == ["NVDA"]


def test_list_positions_status_all_returns_everything():
    session = _session_with_active_and_closed_lots()
    _seed_all_prices(session, 150.0)
    results = list_positions(session, user_id="u1", status="all")
    assert {p.ticker for p in results} == {"NVDA", "OLDPOS"}


def test_list_positions_explicit_closed_still_works():
    session = _session_with_active_and_closed_lots()
    _seed_all_prices(session, 150.0)
    results = list_positions(session, user_id="u1", status="closed")
    assert [p.ticker for p in results] == ["OLDPOS"]


def test_get_position_returns_none_when_missing():
    session = _seeded_session()
    _seed_all_prices(session, 150.0)
    result = get_position(session, user_id="u1", ticker="AAPL")
    assert result is None


def test_list_positions_handles_missing_price():
    """get_price failing for a ticker must not crash the whole list — the
    position comes back with null pricing fields instead."""
    session = _seeded_session()
    # no price rows seeded -> no quote
    results = list_positions(session, user_id="u1")
    assert len(results) == 1
    pos = results[0]
    assert pos.current_shares == 10
    assert pos.avg_cost == 100.0
    assert pos.cost_basis == 1000.0
    assert pos.market_value is None
    assert pos.unrealized_pnl is None
    assert pos.unrealized_pnl_pct is None


def test_get_position_raises_when_ambiguous_across_accounts():
    session = _multi_account_session()
    _seed_all_prices(session, 30.0)
    with pytest.raises(ValueError, match="Chase") as exc_info:
        get_position(session, user_id="u1", ticker="KWEB")
    assert "Fidelity" in str(exc_info.value)


def test_get_position_with_account_name_disambiguates():
    session = _multi_account_session()
    _seed_all_prices(session, 30.0)
    result = get_position(session, user_id="u1", ticker="KWEB", account_name="Fidelity")
    assert result is not None
    assert result.account == "Fidelity"
    assert result.current_shares == 5


def test_get_position_defaults_to_active_only():
    """When a ticker is held active in one account and closed in another,
    get_position should return the single active position instead of raising
    a "multiple accounts" error. This matches list_positions behavior."""
    engine = create_engine("sqlite://")
    SQLModel.metadata.create_all(engine)
    session = Session(engine)
    chase = Account(user_id="u1", name="Chase", tax_type=TaxType.taxable)
    fidelity = Account(user_id="u1", name="Fidelity", tax_type=TaxType.taxable)
    session.add(chase)
    session.add(fidelity)
    session.commit()
    session.refresh(chase)
    session.refresh(fidelity)
    # Active in Chase, closed in Fidelity
    session.add(Lot(user_id="u1", account_id=chase.id, ticker="KWEB",
                    current_shares=10, avg_cost=30.0, avg_cost_source="markdown", status=LotStatus.active))
    session.add(Lot(user_id="u1", account_id=fidelity.id, ticker="KWEB",
                    current_shares=0, avg_cost=25.0, avg_cost_source="markdown", status=LotStatus.closed))
    session.commit()

    _seed_all_prices(session, 35.0)
    # Without account_name, should return the active position (not raise error)
    result = get_position(session, user_id="u1", ticker="KWEB")
    assert result is not None
    assert result.account == "Chase"
    assert result.current_shares == 10
    assert result.status == "active"


# --- price snapshot behaviour -------------------------------------------
#
# These read the prices table rather than patching get_price. Patching the
# lookup would once again test the mock instead of the real path, and the
# real path is exactly what changed.

TODAY = date(2026, 8, 10)


def _with_price(session, ticker: str, price: float, as_of: date):
    upsert_prices(session, [(ticker, as_of, price)])
    return session


def test_position_carries_price_as_of_and_age():
    session = _with_price(_seeded_session(), "NVDA", 150.0, TODAY)
    with patch("app.services.positions.market_today", return_value=TODAY):
        position = list_positions(session, user_id="u1")[0]

    assert position.market_value == 1500.0
    assert position.price_as_of == TODAY
    assert position.price_age_days == 0


def test_stale_price_still_priced_and_not_counted_as_missing():
    """Staleness is reported, not filtered.

    A 30-day-old price still produces a market value; only the complete
    absence of a row counts as "no quote". Judging freshness server-side
    would need a trading calendar -- Monday's newest price is always
    Friday's, and a long weekend stretches that to four days.
    """
    stale = TODAY - timedelta(days=30)
    session = _with_price(_seeded_session(), "NVDA", 150.0, stale)
    with patch("app.services.positions.market_today", return_value=TODAY):
        position = list_positions(session, user_id="u1")[0]

    assert position.market_value == 1500.0
    assert position.price_as_of == stale
    assert position.price_age_days == 30


def test_missing_price_leaves_every_money_field_none():
    session = _seeded_session()  # no price rows at all
    with patch("app.services.positions.market_today", return_value=TODAY):
        position = list_positions(session, user_id="u1")[0]

    assert position.market_value is None
    assert position.unrealized_pnl is None
    assert position.unrealized_pnl_pct is None
    assert position.price_as_of is None
    assert position.price_age_days is None


def test_list_positions_filters_by_account():
    """account_name narrows the list to one account.

    Previously unspecified: list_positions has always accepted account_name,
    but nothing asserted it actually filters -- the parameter could have been
    ignored and every existing test would still pass.
    """
    session = _multi_account_session()
    _seed_all_prices(session, 30.0)

    everywhere = list_positions(session, user_id="u1")
    assert {p.account for p in everywhere} == {"Chase", "Fidelity"}

    only_chase = list_positions(session, user_id="u1", account_name="Chase")
    assert [p.account for p in only_chase] == ["Chase"]
    assert only_chase[0].current_shares == 10


# --- stop / target / bare price ------------------------------------------


def test_position_exposes_bare_price():
    session = _seeded_session()
    _seed_all_prices(session, 150.0)
    pos = list_positions(session, user_id="u1")[0]
    assert pos.price == 150.0
    assert pos.market_value == 1500.0


def test_price_is_none_when_ticker_unpriced():
    session = _seeded_session()  # no price rows
    pos = list_positions(session, user_id="u1")[0]
    assert pos.price is None
    assert pos.market_value is None


def test_closed_lot_with_zero_shares_still_reports_a_price():
    """The reason `price` must come from the quote, not from division.

    A closed lot has current_shares == 0. Deriving the unit price as
    market_value / current_shares would raise ZeroDivisionError here -- and
    only here, since the default query hides closed lots entirely.
    """
    session = _session_with_active_and_closed_lots()
    _seed_all_prices(session, 150.0)

    results = list_positions(session, user_id="u1", status="all")

    closed = next(p for p in results if p.ticker == "OLDPOS")
    assert closed.current_shares == 0
    assert closed.price == 150.0
    assert closed.market_value == 0.0


def test_targets_default_to_none():
    session = _seeded_session()
    _seed_all_prices(session, 150.0)
    pos = list_positions(session, user_id="u1")[0]
    assert pos.stop is None
    assert pos.target1 is None
    assert pos.target2 is None


def test_targets_are_read_from_the_lot():
    session = _seeded_session()
    _seed_all_prices(session, 150.0)
    lot = session.exec(select(Lot).where(Lot.ticker == "NVDA")).one()
    lot.stop = 90.0
    lot.target1 = 180.0
    lot.target2 = 220.0
    # Each level travels with its order state -- the database pairs them,
    # so a level written alone is rejected rather than quietly stored.
    lot.stop_order = "unknown"
    lot.target1_order = "unknown"
    lot.target2_order = "unknown"
    session.add(lot)
    session.commit()

    pos = list_positions(session, user_id="u1")[0]
    assert pos.stop == 90.0
    assert pos.target1 == 180.0
    assert pos.target2 == 220.0


# --- day change ----------------------------------------------------------
#
# The two dates come from resolve_day_pair, so these tests seed real rows on
# two trading days rather than patching anything.
#
# The distinction that matters throughout: `null` means "no comparable prior
# day", `0` means "there was one and the price did not move". Collapsing them
# lets a position that simply held steady vanish from the counts, and lets a
# position bought yesterday enter the totals as if it were flat.

D = date(2026, 8, 14)
D_PREV = date(2026, 8, 13)


def _two_day_session(shares=40, avg_cost=50.0, prev=100.0, today=101.81):
    session = _seeded_session()
    lot = session.exec(select(Lot)).one()
    lot.current_shares = shares
    lot.avg_cost = avg_cost
    session.add(lot)
    session.commit()
    if prev is not None:
        upsert_prices(session, [("NVDA", D_PREV, prev)])
    upsert_prices(session, [("NVDA", D, today)])
    return session


def test_a_position_with_a_comparable_day_reports_the_change():
    session = _two_day_session()

    (p,) = list_positions(session, user_id="u1")

    assert p.prev_price == 100.0
    assert p.day_change == pytest.approx(40 * (101.81 - 100.0))


def test_the_day_percentage_is_measured_against_the_previous_market_value():
    # avg_cost 50 vs prev price 100: cost basis is 2000, prior market value
    # 4000. Both denominators produce a number, and with them equal the two
    # would be indistinguishable -- which is how this repository once shipped
    # a card measured from the wrong basis.
    session = _two_day_session(shares=40, avg_cost=50.0, prev=100.0, today=101.0)

    (p,) = list_positions(session, user_id="u1")

    assert p.day_change == pytest.approx(40.0)
    assert p.day_change_pct == pytest.approx(40.0 / 4000.0 * 100)
    assert p.day_change_pct != pytest.approx(40.0 / 2000.0 * 100)


def test_a_position_with_no_price_on_the_previous_day_reports_null():
    # Bought after D_prev. There is nothing to compare against, and saying
    # "0" would put it in the totals as a position that did not move.
    session = _two_day_session(prev=None)

    (p,) = list_positions(session, user_id="u1")

    assert p.prev_price is None
    assert p.day_change is None
    assert p.day_change_pct is None


def test_a_position_that_did_not_move_reports_zero_not_null():
    # The mirror case, and the one a naive `or 0` breaks: this position DOES
    # have a comparable day, so it belongs in the counts.
    session = _two_day_session(prev=100.0, today=100.0)

    (p,) = list_positions(session, user_id="u1")

    assert p.day_change == 0
    assert p.day_change is not None
    assert p.day_change_pct == 0


def test_day_fields_are_null_when_there_is_only_one_trading_day():
    session = _seeded_session()
    upsert_prices(session, [("NVDA", D, 101.0)])

    (p,) = list_positions(session, user_id="u1")

    assert p.prev_price is None and p.day_change is None
    # The current price is unaffected -- one trading day is enough for that.
    assert p.price == 101.0


def test_a_ticker_not_quoted_on_the_current_day_is_null_not_flat():
    """A per-ticker refresh gap must not read as "held steady".

    `quote` is each ticker's OWN newest row, which is not necessarily the
    globally resolved D. When today's fetch failed for one ticker -- an
    ordinary partial-failure outcome, since fetch_closes reports per-ticker
    failures -- that ticker's newest row IS D_prev. Subtracting it from
    itself gives exactly 0, and 0 here claims the price did not move when
    the truth is nobody asked.

    The other ticker in this test is quoted on both days, so D and D_prev
    still resolve to the two dates; without it there would be no D at all
    and the case could not arise.
    """
    session = _seeded_session()
    lot = session.exec(select(Lot)).one()
    account_id = lot.account_id
    session.add(Lot(user_id="u1", account_id=account_id, ticker="AVGO",
                    current_shares=5, avg_cost=10.0, avg_cost_source="markdown", status=LotStatus.active))
    session.commit()

    upsert_prices(session, [("NVDA", D_PREV, 100.0), ("NVDA", D, 101.0)])
    upsert_prices(session, [("AVGO", D_PREV, 400.0)])  # today's fetch failed

    by_ticker = {p.ticker: p for p in list_positions(session, user_id="u1")}

    assert by_ticker["NVDA"].day_change == pytest.approx(10.0)
    assert by_ticker["AVGO"].day_change is None, (
        "AVGO was not quoted on D; reporting 0 claims it held steady"
    )
    assert by_ticker["AVGO"].prev_price is None
    # And the date with it. This is the shape the pairing actually needs:
    # in the single-ticker case there is no resolvable day pair at all, so
    # an implementation that always returns the resolved prev day still
    # yields None there and the mutation is invisible. Here the pair DOES
    # resolve -- NVDA supplies it -- and only the per-position predicate
    # keeps AVGO from being captioned "compared against 08-13".
    assert by_ticker["AVGO"].prev_price_as_of is None


def test_the_previous_day_comes_back_with_its_date():
    # The page has to say WHICH day it is comparing against, and deriving
    # that from a second request to the summary endpoint would reintroduce
    # exactly the cross-request drift the summary carries dates to expose.
    session = _two_day_session()

    (p,) = list_positions(session, user_id="u1")

    assert p.prev_price_as_of == D_PREV


def test_the_previous_day_date_is_absent_whenever_the_price_is():
    # The pairing, not just the presence. A date without a price would put
    # "compared against 08-13" on a row that was never compared; asserting
    # only the happy case passes for an implementation that always returns
    # the resolved date.
    session = _two_day_session(prev=None)

    (p,) = list_positions(session, user_id="u1")

    assert p.prev_price is None
    assert p.prev_price_as_of is None
