from datetime import date, timedelta

from sqlmodel import Session, SQLModel, create_engine, select

from app.market_calendar import market_today
from app.models import Account, Lot, DailySnapshot, LotStatus, TaxType
import pytest

from app.services.portfolio import get_portfolio_summary
from app.services.positions import list_positions
from app.services.prices import upsert_prices


def _price(session: Session, **by_ticker: float) -> None:
    """Seed today's price for each named ticker.

    Prices come from the database now, so these tests write rows instead of
    patching the lookup -- patching would test the mock rather than the read
    path that changed. A ticker simply left out has no quote at all.
    """
    upsert_prices(session, [(t, market_today(), p) for t, p in by_ticker.items()])


def _seeded_session():
    engine = create_engine("sqlite://")
    SQLModel.metadata.create_all(engine)
    session = Session(engine)
    account = Account(user_id="u1", name="Chase", tax_type=TaxType.taxable)
    session.add(account)
    session.commit()
    session.refresh(account)
    session.add(Lot(user_id="u1", account_id=account.id, ticker="NVDA",
                     current_shares=10, avg_cost=100.0, avg_cost_source="markdown"))
    session.add(Lot(user_id="u1", account_id=account.id, ticker="AVGO",
                     current_shares=5, avg_cost=400.0, avg_cost_source="markdown"))
    session.commit()
    return session


def test_summary_aggregates_all_positions():
    session = _seeded_session()
    _price(session, NVDA=150.0, AVGO=420.0)
    summary = get_portfolio_summary(session, user_id="u1", today=date(2026, 8, 7))
    assert summary.total_cost_basis == 1000.0 + 2000.0
    assert summary.total_market_value == 1500.0 + 2100.0
    assert summary.total_unrealized_pnl == 600.0


def test_summary_upserts_daily_snapshot():
    """Two calls on the same day update one row rather than appending.

    No `today` argument: the prices are seeded at market_today(), so the
    default keeps the label and the gate on the same date. Injecting a
    different one is covered separately below.
    """
    session = _seeded_session()
    _price(session, NVDA=150.0, AVGO=420.0)
    get_portfolio_summary(session, user_id="u1")
    get_portfolio_summary(session, user_id="u1")
    rows = session.exec(select(DailySnapshot).where(DailySnapshot.user_id == "u1")).all()
    assert len(rows) == 1
    assert rows[0].total_market_value == 3600.0


def test_summary_excludes_positions_with_failed_price_lookup():
    """A None market_value/unrealized_pnl (failed price lookup) must not
    crash the sum, and must not be silently counted as contributing 0 —
    the position is excluded from the totals entirely, and
    positions_missing_price reports how many were excluded so callers know
    the total is partial rather than complete."""
    session = _seeded_session()
    _price(session, NVDA=150.0)  # AVGO deliberately unpriced
    summary = get_portfolio_summary(session, user_id="u1", today=date(2026, 8, 7))
    # Only NVDA priced: cost_basis 1000, market_value 1500, pnl 500.
    # AVGO (cost_basis 2000) is excluded entirely, not treated as 0.
    assert summary.total_cost_basis == 1000.0
    assert summary.total_market_value == 1500.0
    assert summary.total_unrealized_pnl == 500.0
    assert summary.positions_missing_price == 1


def test_summary_skips_daily_snapshot_when_positions_unpriced():
    """When positions_missing_price > 0, the summary is returned with
    partial (honest) totals, but no DailySnapshot is written. Writing a
    partial snapshot would permanently record an understated value in the
    historical series with no way to distinguish it from a real data point."""
    session = _seeded_session()
    _price(session, NVDA=150.0)  # AVGO deliberately unpriced
    summary = get_portfolio_summary(session, user_id="u1", today=date(2026, 8, 7))
    # Verify the returned summary is still partial but honest
    assert summary.total_cost_basis == 1000.0
    assert summary.total_market_value == 1500.0
    assert summary.positions_missing_price == 1
    # Verify no DailySnapshot was written
    rows = session.exec(select(DailySnapshot).where(
        DailySnapshot.user_id == "u1",
        DailySnapshot.snapshot_date == date(2026, 8, 7)
    )).all()
    assert len(rows) == 0


# --- snapshot only on a fully-current day --------------------------------


def _stale_price(session: Session, ticker: str, price: float, days_ago: int) -> None:
    upsert_prices(session, [(ticker, market_today() - timedelta(days=days_ago), price)])


def test_stale_price_blocks_the_snapshot_but_not_the_totals():
    """The condition this change exists to tighten.

    Stale prices still compute a market value, so the old
    `positions_missing_price == 0` test is now ALWAYS true -- a stalled
    fetcher would write an identical snapshot every day, leaving a flat
    stretch of history indistinguishable from a genuinely quiet market.
    History is better off with a gap.
    """
    session = _seeded_session()
    _price(session, NVDA=150.0)
    _stale_price(session, "AVGO", 420.0, days_ago=3)

    summary = get_portfolio_summary(session, user_id="u1", today=date(2026, 8, 7))

    # The stale price still counts toward the totals, and is NOT "missing".
    assert summary.total_market_value == 1500.0 + 2100.0
    assert summary.positions_missing_price == 0

    # But no snapshot: not every price is from today.
    rows = session.exec(select(DailySnapshot).where(DailySnapshot.user_id == "u1")).all()
    assert rows == []


def test_snapshot_written_when_every_price_is_from_today():
    session = _seeded_session()
    _price(session, NVDA=150.0, AVGO=420.0)

    get_portfolio_summary(session, user_id="u1")

    rows = session.exec(select(DailySnapshot).where(DailySnapshot.user_id == "u1")).all()
    assert len(rows) == 1
    assert rows[0].snapshot_date == market_today()
    assert rows[0].total_market_value == 3600.0


def test_no_positions_at_all_still_writes_a_snapshot():
    """An empty portfolio is a real, recordable state -- total zero.

    `all()` over an empty sequence is True, which is the behaviour we want
    here; spelled out as a test so it is a decision rather than an accident.
    """
    engine = create_engine("sqlite://")
    SQLModel.metadata.create_all(engine)
    session = Session(engine)
    account = Account(user_id="u1", name="Chase", tax_type=TaxType.taxable)
    session.add(account)
    session.commit()

    get_portfolio_summary(session, user_id="u1", today=date(2026, 8, 7))

    rows = session.exec(select(DailySnapshot).where(DailySnapshot.user_id == "u1")).all()
    assert len(rows) == 1
    assert rows[0].total_market_value == 0


# --- the injected `today` must govern the gate, not just the label -------

INJECTED = date(2026, 8, 7)


def test_injected_today_governs_the_snapshot_gate():
    """`today` must decide BOTH the label and whether to write.

    If the gate quietly used the real clock instead, this would not write:
    the prices are dated 2026-08-07, which is not the actual today.
    """
    session = _seeded_session()
    upsert_prices(session, [("NVDA", INJECTED, 150.0), ("AVGO", INJECTED, 420.0)])

    get_portfolio_summary(session, user_id="u1", today=INJECTED)

    rows = session.exec(select(DailySnapshot).where(DailySnapshot.user_id == "u1")).all()
    assert len(rows) == 1
    assert rows[0].snapshot_date == INJECTED
    assert rows[0].total_market_value == 3600.0


def test_prices_from_a_different_day_than_the_injected_today_block_the_snapshot():
    """The mirror image: prices dated today, but asked to snapshot 08-07.

    A gate reading the real clock would happily write here, labelling
    today's totals with someone else's date.
    """
    session = _seeded_session()
    _price(session, NVDA=150.0, AVGO=420.0)  # dated market_today(), not INJECTED

    get_portfolio_summary(session, user_id="u1", today=INJECTED)

    rows = session.exec(select(DailySnapshot).where(DailySnapshot.user_id == "u1")).all()
    assert rows == []


# --- day change, aggregated ----------------------------------------------
#
# The portfolio and account figures come from the same resolve_day_pair the
# per-position ones do, so these seed real rows on two trading days.
#
# The response carries the dates it used. Positions and the summary are two
# separate HTTP requests on the overview page, and a refresh landing between
# them would make the stamp and the table disagree; carrying the dates makes
# that visible rather than silent.

D = date(2026, 8, 14)
D_PREV = date(2026, 8, 13)


def _two_days(session: Session, **by_ticker: tuple) -> None:
    """Seed (prev, today) prices per ticker. None for either means no row."""
    for ticker, (prev, today) in by_ticker.items():
        if prev is not None:
            upsert_prices(session, [(ticker, D_PREV, prev)])
        if today is not None:
            upsert_prices(session, [(ticker, D, today)])


def test_the_portfolio_day_change_sums_only_comparable_positions():
    session = _seeded_session()
    # NVDA moved +72.40 over 10 shares; AVGO has no previous day at all.
    _two_days(session, NVDA=(100.0, 107.24), AVGO=(None, 420.0))

    s = get_portfolio_summary(session, user_id="u1", today=D)

    assert s.day_change == pytest.approx(72.40)
    assert s.positions_with_day_data == 1
    assert s.positions_up == 1
    assert s.positions_down == 0


def test_the_portfolio_day_change_equals_the_sum_of_the_positions():
    session = _seeded_session()
    _two_days(session, NVDA=(100.0, 107.24), AVGO=(400.0, 394.0))

    s = get_portfolio_summary(session, user_id="u1", today=D)
    positions = list_positions(session, user_id="u1")

    assert s.day_change == pytest.approx(
        sum(p.day_change for p in positions if p.day_change is not None)
    )


def test_a_position_that_did_not_move_counts_as_having_data_but_neither_way():
    session = _seeded_session()
    _two_days(session, NVDA=(100.0, 100.0), AVGO=(400.0, 394.0))

    s = get_portfolio_summary(session, user_id="u1", today=D)

    assert s.positions_with_day_data == 2
    assert s.positions_up == 0
    assert s.positions_down == 1
    # up + down is deliberately allowed to be less than the count with data.
    assert s.positions_up + s.positions_down < s.positions_with_day_data


def test_the_day_percentage_is_measured_against_the_previous_market_value():
    session = _seeded_session()
    # Prior market value 1000 + 2000 = 3000; cost basis is also 1000 + 2000.
    # So the shares are changed to make the two diverge.
    lot = session.exec(select(Lot).where(Lot.ticker == "NVDA")).one()
    lot.avg_cost = 10.0          # cost basis 100, prior market value 1000
    session.add(lot)
    session.commit()
    _two_days(session, NVDA=(100.0, 110.0), AVGO=(400.0, 400.0))

    s = get_portfolio_summary(session, user_id="u1", today=D)

    prior_value = 10 * 100.0 + 5 * 400.0
    assert s.day_change == pytest.approx(100.0)
    assert s.day_change_pct == pytest.approx(100.0 / prior_value * 100)


def test_the_summary_reports_the_dates_it_used():
    session = _seeded_session()
    _two_days(session, NVDA=(100.0, 107.24), AVGO=(400.0, 394.0))

    s = get_portfolio_summary(session, user_id="u1", today=D)

    assert s.day_as_of == D
    assert s.day_prev_as_of == D_PREV


def test_one_trading_day_leaves_the_day_figures_empty_without_raising():
    session = _seeded_session()
    _two_days(session, NVDA=(None, 150.0), AVGO=(None, 420.0))

    s = get_portfolio_summary(session, user_id="u1", today=D)

    assert s.day_change is None
    assert s.day_change_pct is None
    assert s.day_as_of is None and s.day_prev_as_of is None
    assert s.positions_with_day_data == 0
    # The rest of the summary is unaffected -- one trading day is plenty
    # for a market value.
    assert s.total_market_value == pytest.approx(10 * 150.0 + 5 * 420.0)


def test_account_day_change_is_grouped_by_account():
    session = _seeded_session()
    other = Account(user_id="u1", name="Roth", tax_type=TaxType.tax_free)
    session.add(other)
    session.commit()
    session.refresh(other)
    session.add(Lot(user_id="u1", account_id=other.id, ticker="TSLA",
                    current_shares=2, avg_cost=300.0, avg_cost_source="markdown"))
    session.commit()
    _two_days(session, NVDA=(100.0, 110.0), AVGO=(400.0, 400.0), TSLA=(300.0, 290.0))

    s = get_portfolio_summary(session, user_id="u1", today=D)
    by_account = {a.account: a for a in s.accounts_day}

    assert by_account["Chase"].day_change == pytest.approx(100.0)
    assert by_account["Roth"].day_change == pytest.approx(-20.0)


def test_the_account_response_still_carries_no_money():
    """The day figures went into the summary, not into AccountOut.

    AccountOut has carried id / name / tax_type / created_at / position_count
    and nothing else since accounts-capability drew that line on purpose --
    the accounts page joins money in from /api/positions by name. Slipping a
    day figure in here would cross it, and would make the accounts page and
    the overview each resolve "which two days" separately.
    """
    from dataclasses import fields

    from app.services.accounts import AccountOut

    names = {f.name for f in fields(AccountOut)}
    assert not any("day" in n for n in names), sorted(names)
    assert not any(n.startswith(("total_", "market_", "unrealized_")) for n in names)
