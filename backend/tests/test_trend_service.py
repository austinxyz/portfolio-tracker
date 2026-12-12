"""The time-weighted return core.

The whole page rests on one idea: money moving IN is not performance.
Production has 134 trades landing on 73 of roughly 155 trading days in the
price window, so a raw market-value curve is lifted by fresh cash on about
every other day. Cash is therefore treated as outside the portfolio
boundary -- every buy is an inflow, every sell an outflow -- which is also
why none of this needs a cash account or any record of deposits.

The functions here are deliberately pure and take per-ticker MARKET VALUES
rather than prices and shares. That is not a convenience: it makes the
basket fall out of the data structure. A ticker with no price on a given
day simply has no key that day, so "priced on both ends of this segment"
is exactly `prev.keys() & curr.keys()` and cannot be forgotten.
"""

import datetime as dt

import pytest

from app.models import Trade, TradeAction
from app.services.annual import shares_held_at
from app.services.trend import (
    Slice,
    chain,
    parse_slice,
    segment_return,
    shares_at_close,
    trend_series,
)


class TestOneSegment:
    def test_price_move_with_no_trading_is_the_return(self):
        # 1000 -> 1100 with nothing bought or sold.
        r = segment_return(prev={"AAA": 1000.0}, curr={"AAA": 1100.0}, flow={})

        assert r == pytest.approx(0.10)


class TestBuyingIsNotPerformance:
    def test_a_purchase_mid_series_leaves_the_cumulative_return_alone(self):
        """The control group, and the only assertion that actually pins this.

        Two runs over the SAME price path -- 10 -> 11 -> 12 on one ticker --
        differing only in that the second buys 50 more shares on day two.
        Raw market value ends at 1200 in one and 1800 in the other, a 50%
        difference that is entirely deposited cash. The time-weighted
        return must not notice.

        Asserting something weaker, such as "the return is positive" or
        "the return is under 50%", passes implementations that count part
        of the purchase as gain.
        """
        untouched = chain([
            ({"AAA": 1000.0}, {}),                    # 100 sh @ 10
            ({"AAA": 1100.0}, {}),                    # 100 sh @ 11
            ({"AAA": 1200.0}, {}),                    # 100 sh @ 12
        ])
        bought_into = chain([
            ({"AAA": 1000.0}, {}),                    # 100 sh @ 10
            ({"AAA": 1650.0}, {"AAA": 550.0}),        # 150 sh @ 11, bought 50 @ 11
            ({"AAA": 1800.0}, {}),                    # 150 sh @ 12
        ])

        assert bought_into.cumulative == pytest.approx(untouched.cumulative)
        assert untouched.cumulative == pytest.approx(0.20)


class TestFeesSitOutsideTheBoundary:
    def test_a_fee_does_not_move_the_return(self):
        """Fees are invisible here, and that is a consequence, not an oversight.

        Cash is outside the portfolio boundary and a fee is paid out of
        cash, so it never touches the securities-side numerator or
        denominator. The first version of the spec asked for the fee to
        "show up as a fall in market value" while ALSO excluding it from the
        flow -- those are opposites: excluding it does not make it a drag,
        it makes it vanish. Charging it as a drag would mean taking the
        flow as the cash actually surrendered (price x shares + fee), which
        is a different convention.

        The owner chose the invisible convention on 2026-08-21, modern
        commissions being near zero against the 2-4pp the missing dividends
        cost. This case exists so that nobody later half-includes the fee
        and silently moves the number.
        """
        # Price flat at 10, 100 shares becoming 150. The flow is the value
        # the securities side RECEIVED (50 x 10), not the cash surrendered
        # (50 x 10 + 20 fee).
        r = segment_return(
            prev={"AAA": 1000.0},
            curr={"AAA": 1500.0},
            flow={"AAA": 500.0},
        )

        assert r == pytest.approx(0.0)

        # And the other convention really is distinguishable: had the flow
        # been the cash surrendered, the fee would read as a 2% loss. This
        # asserts the two conventions DIFFER, so the choice above is a
        # choice rather than a coincidence of the fixture.
        as_cash_surrendered = segment_return(
            prev={"AAA": 1000.0},
            curr={"AAA": 1500.0},
            flow={"AAA": 520.0},
        )
        assert as_cash_surrendered == pytest.approx(-0.02)
        assert as_cash_surrendered != pytest.approx(r)


class TestBasketIsTheIntersection:
    def test_a_holding_that_gains_a_price_does_not_read_as_a_rise(self):
        """The failure "backfill a price later" causes, every time.

        BBB has no price on the first day and one on the second. Nothing
        else moves. Counting BBB's whole 5000 into the closing side while
        the opening side never saw it produces a 500% jump that looks
        exactly like a real one on a chart -- and it appears on precisely
        the day someone fixed the data.

        The basket is the INTERSECTION, so BBB is out of this segment
        entirely and the segment is flat.
        """
        r = segment_return(
            prev={"AAA": 1000.0},                    # BBB unpriced here
            curr={"AAA": 1000.0, "BBB": 5000.0},     # BBB priced now
            flow={},
        )

        assert r == pytest.approx(0.0)

    def test_flows_are_restricted_to_the_basket_too(self):
        """Buying something unpriced must not subtract from the priced ones.

        A flow counted outside the basket lands in the numerator over a
        denominator that never contained it -- here it would read as a 200%
        loss on a day AAA did not move.
        """
        r = segment_return(
            prev={"AAA": 1000.0},
            curr={"AAA": 1000.0},                    # CCC still unpriced
            flow={"CCC": 2000.0},                    # bought CCC today
        )

        assert r == pytest.approx(0.0)


class TestUndefinedSegments:
    def test_an_empty_basket_is_not_a_flat_day(self):
        """None, never 0.0.

        Returning zero asserts "nothing moved", which is a claim about the
        world. An empty basket supports no claim at all -- and on a
        two-ticker bucket slice it happens as soon as both go unpriced.
        """
        assert segment_return(prev={"AAA": 1000.0}, curr={"BBB": 900.0}, flow={}) is None

    def test_a_worthless_opening_side_is_undefined_too(self):
        """Division guard, and it is not hypothetical.

        A basket can be non-empty and still worth nothing: a holding priced
        at 0 on the opening day. There is no return from zero -- any
        closing value is an infinite gain -- so the segment is undefined
        for the same reason an empty basket is.
        """
        assert segment_return(prev={"AAA": 0.0}, curr={"AAA": 5.0}, flow={}) is None

    def test_skipped_segments_are_counted_not_carried_as_zero(self):
        run = chain([
            ({"AAA": 1000.0}, {}),
            ({}, {}),                 # nothing priced
            ({"AAA": 1100.0}, {}),
        ])

        # Two undefined boundaries (into the gap and out of it), and the
        # 10% move is NOT credited across the gap.
        assert run.skipped == 2
        assert run.cumulative == pytest.approx(0.0)


class TestPointsStayOnTheirOwnDay:
    """A point's figures must describe the point's own day.

    `chain()` used to drop days it could not price a segment for, while
    the caller indexed the result by day ordinal -- so one missing entry
    shifted every later day by one. The truncation that followed hid the
    length mismatch, not the shift.
    """

    def test_an_undefined_segment_still_occupies_its_day(self):
        # Day 2 prices only BBB, so the basket it shares with day 1 (AAA
        # only) is empty and its segment is undefined. Both days are
        # otherwise drawable: each has a priced holding.
        run = chain([
            ({"AAA": 100.0}, {}),
            ({"AAA": 110.0}, {}),
            ({"BBB": 50.0}, {}),
            ({"BBB": 55.0}, {}),
        ])

        assert len(run.points) == 4
        assert run.points[2] is None

    def test_the_day_after_a_gap_carries_its_own_cumulative(self):
        run = chain([
            ({"AAA": 100.0}, {}),
            ({"AAA": 110.0}, {}),
            ({"BBB": 50.0}, {}),
            ({"BBB": 55.0}, {}),
        ])

        # +10% on day 1, nothing creditable on day 2, +10% on day 3.
        assert run.points[3] == pytest.approx(0.21)


def _trade(day: str, action: TradeAction, shares: float, price: float, fees: float = 0.0) -> Trade:
    import uuid

    return Trade(
        lot_id=uuid.uuid4(),
        action=action,
        shares=shares,
        price=price,
        fees=fees,
        trade_date=dt.date.fromisoformat(day),
    )


class TestWhichEndOfTheDay:
    """`shares_held_at` answers for the OPEN; V_t needs the CLOSE.

    Off by one day here is not loud. It shifts every flow one segment
    against its own price move, which perturbs the curve slightly and
    breaks nothing -- there is no exception and no obviously wrong number,
    just a return that is quietly not the portfolio's.

    So the two ways of saying "shares at the close of d" are reconciled
    against each other: add the day's own trades to its opening balance, or
    read the opening balance of the next trading day. They are the same
    quantity, and this is the only place that says so.
    """

    def test_close_of_a_day_equals_the_open_of_the_next(self):
        trades = [
            _trade("2026-03-02", TradeAction.buy, 10, 100.0),
            _trade("2026-03-03", TradeAction.buy, 5, 110.0),
            _trade("2026-03-04", TradeAction.sell, 3, 120.0),
        ]
        current = 112.0  # whatever it holds now

        for day, nxt in [
            ("2026-03-02", "2026-03-03"),
            ("2026-03-03", "2026-03-04"),
            ("2026-03-04", "2026-03-05"),
        ]:
            close = shares_at_close(
                dt.date.fromisoformat(day), current_shares=current, trades=trades
            )
            next_open = shares_held_at(
                dt.date.fromisoformat(nxt), current_shares=current, trades=trades
            )
            assert close == pytest.approx(next_open), day

    def test_the_open_and_the_close_actually_differ_on_a_trading_day(self):
        """Or the reconciliation above would hold for any implementation."""
        trades = [_trade("2026-03-02", TradeAction.buy, 10, 100.0)]
        day = dt.date.fromisoformat("2026-03-02")

        assert shares_held_at(day, current_shares=110.0, trades=trades) == pytest.approx(100.0)
        assert shares_at_close(day, current_shares=110.0, trades=trades) == pytest.approx(110.0)


class TestWhereTheCurveStarts:
    def test_the_origin_moves_to_the_first_computable_day(self):
        """Not a fixed calendar date -- the first day that can carry a return.

        The window's first day has nothing priced, so it cannot be the 0%
        origin: a curve anchored there would credit the whole of the second
        day's value as a gain. The origin is the first day the basket is
        non-empty, and the run reports which day that was.

        A fixed origin agrees with this on any fixture whose first day
        happens to be priced, so the fixture deliberately makes them
        disagree.
        """
        run = chain([
            ({}, {}),                       # nothing priced yet
            ({"AAA": 1000.0}, {}),          # <- the real origin
            ({"AAA": 1100.0}, {}),
        ])

        assert run.first_index == 1
        # One entry per input day, so the origin sits at the day it belongs
        # to and the unpriced day carries no value at all -- asserting
        # `points[0] == 0.0` would put the origin on the wrong date.
        assert run.points[0] is None
        assert run.points[1] == pytest.approx(0.0)
        assert run.cumulative == pytest.approx(0.10)


# --------------------------------------------------------------------------
# From here down the series is built out of a real database rather than
# hand-fed values, because the parts that go wrong are the joins: which
# lots, which trades, which prices, and on which days.
# --------------------------------------------------------------------------


def _engine():
    from sqlalchemy.pool import StaticPool
    from sqlmodel import Session, SQLModel, create_engine

    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    SQLModel.metadata.create_all(engine)
    return Session(engine)


def _seed_multi(session, *, accounts, prices):
    """accounts: {account_name: {ticker: shares}}."""
    from app.models import Account, Lot, TaxType
    from app.services.prices import upsert_prices

    made = {}
    for name, holdings in accounts.items():
        account = Account(user_id="u1", name=name, tax_type=TaxType.taxable)
        session.add(account)
        session.commit()
        session.refresh(account)
        for ticker, shares in holdings.items():
            session.add(
                Lot(
                    user_id="u1",
                    account_id=account.id,
                    ticker=ticker,
                    current_shares=shares,
                    avg_cost=1.0,
                    avg_cost_source="markdown",
                )
            )
        made[name] = account
    session.commit()

    rows = []
    for ticker, by_day in prices.items():
        for day, value in by_day.items():
            rows.append((ticker, dt.date.fromisoformat(day), value))
    upsert_prices(session, rows)
    return made


def _seed(session, *, holdings, prices, trades=()):
    """holdings: {ticker: shares}. prices: {ticker: {isoday: price}}."""
    import uuid as _uuid

    from app.models import Account, Lot, TaxType
    from app.services.prices import upsert_prices

    account = Account(user_id="u1", name="Chase", tax_type=TaxType.taxable)
    session.add(account)
    session.commit()
    session.refresh(account)

    lots = {}
    for ticker, shares in holdings.items():
        lot = Lot(
            user_id="u1",
            account_id=account.id,
            ticker=ticker,
            current_shares=shares,
            avg_cost=1.0,
            avg_cost_source="markdown",
        )
        session.add(lot)
        lots[ticker] = lot
    session.commit()
    for lot in lots.values():
        session.refresh(lot)

    rows = []
    for ticker, by_day in prices.items():
        for day, value in by_day.items():
            rows.append((ticker, dt.date.fromisoformat(day), value))
    if rows:
        upsert_prices(session, rows)

    for ticker, action, shares, price, day in trades:
        session.add(
            Trade(
                lot_id=lots[ticker].id,
                action=action,
                shares=shares,
                price=price,
                fees=0.0,
                trade_date=dt.date.fromisoformat(day),
            )
        )
    session.commit()
    _ = _uuid
    return account


class TestPointValue:
    """The money on a day is not the same population as that day's return.

    `segment_return` divides by the comparable basket -- the tickers priced
    on BOTH ends. A holding missing a quote on either end is outside the
    return while still being that day's money. The two agree on almost
    every day, which is exactly why an implementation that reports one
    where it means the other cannot be told apart from a correct one.
    """

    def test_the_amount_is_that_days_priced_market_value(self):
        session = _engine()
        _seed(
            session,
            holdings={"AAA": 100.0, "BBB": 10.0, "CCC": 5.0, "DDD": 7.0},
            prices={
                "AAA": {"2026-03-02": 10.0, "2026-03-03": 11.0},
                "BBB": {"2026-03-02": 20.0, "2026-03-03": 20.0},
                "CCC": {"2026-03-02": 4.0, "2026-03-03": 4.0},
                # DDD is never priced: it is money, but not money we can see.
                "SPY": {"2026-03-02": 500.0, "2026-03-03": 505.0},
            },
        )

        out = trend_series(session, user_id="u1")

        # 100*11 + 10*20 + 5*4 == 1320, and DDD contributes nothing.
        assert out.points[-1].value == pytest.approx(1320.0)

    def test_the_amount_includes_a_holding_the_segment_excludes(self):
        """The one input where the two populations disagree.

        BBB is priced on 03-03 but not on 03-02, so it is outside the
        segment's comparable basket while being part of 03-03's money.
        On a fixture where every holding is priced on both days the two
        sums are equal, and summing the basket looks exactly like summing
        everything priced.
        """
        session = _engine()
        _seed(
            session,
            holdings={"AAA": 100.0, "BBB": 10.0},
            prices={
                "AAA": {"2026-03-02": 10.0, "2026-03-03": 11.0},
                "BBB": {"2026-03-03": 20.0},
                "SPY": {"2026-03-02": 500.0, "2026-03-03": 505.0},
            },
        )

        out = trend_series(session, user_id="u1")

        # 100*11 + 10*20. The basket is AAA alone, worth 1100.
        assert out.points[-1].value == pytest.approx(1300.0)

    def test_the_amount_follows_the_slice(self):
        session = _engine()
        _seed_multi(
            session,
            accounts={"Chase": {"AAA": 100.0}, "Fidelity": {"BBB": 10.0}},
            prices={
                "AAA": {"2026-03-02": 10.0, "2026-03-03": 11.0},
                "BBB": {"2026-03-02": 20.0, "2026-03-03": 20.0},
                "SPY": {"2026-03-02": 500.0, "2026-03-03": 505.0},
            },
        )

        out = trend_series(session, user_id="u1", slice=parse_slice("acct:Chase"))

        # Chase only: 100*11. Fidelity's 200 must not be in it.
        assert out.points[-1].value == pytest.approx(1100.0)


class TestPointSegment:
    """The move since the previous drawn point, or nothing at all.

    Three cases, written apart on purpose: testing only the middle one
    leaves both `null` branches at zero coverage, and `0.0` reads as a
    claim that the portfolio did not move.
    """

    def test_an_ordinary_point_carries_its_own_segment(self):
        session = _engine()
        _seed(
            session,
            holdings={"AAA": 100.0},
            prices={
                "AAA": {
                    "2026-03-02": 10.0,
                    "2026-03-03": 11.0,
                    "2026-03-04": 12.1,
                },
                "SPY": {
                    "2026-03-02": 500.0,
                    "2026-03-03": 505.0,
                    "2026-03-04": 510.0,
                },
            },
        )

        out = trend_series(session, user_id="u1")

        # The last point is +10% on the day, not the +21% since the start.
        assert out.points[-1].segment == pytest.approx(10.0)

    def test_the_first_point_has_no_segment(self):
        session = _engine()
        _seed(
            session,
            holdings={"AAA": 100.0},
            prices={
                "AAA": {"2026-03-02": 10.0, "2026-03-03": 11.0},
                "SPY": {"2026-03-02": 500.0, "2026-03-03": 505.0},
            },
        )

        out = trend_series(session, user_id="u1")

        assert out.points[0].segment is None

    def test_the_point_after_a_break_has_no_segment(self):
        session = _engine()
        _seed(
            session,
            holdings={"AAA": 100.0},
            prices={
                "AAA": {
                    "2026-03-02": 10.0,
                    "2026-03-03": 11.0,
                    "2026-03-04": 12.1,
                },
                # SPY cannot price 03-03, so that day is dropped from both
                # lines and 03-04 opens a new segment with nothing to
                # measure against.
                "SPY": {"2026-03-02": 500.0, "2026-03-04": 510.0},
            },
        )

        out = trend_series(session, user_id="u1")

        assert out.points[-1].break_before is True
        assert out.points[-1].segment is None


class TestPointOutsideSegment:
    """The only place the two populations can be seen to disagree.

    `value` minus the basket's closing value is exactly these holdings,
    and a reader cannot derive that from the figures the readout shows.
    """

    def test_a_holding_the_basket_excludes_is_counted(self):
        session = _engine()
        _seed(
            session,
            holdings={"AAA": 100.0, "BBB": 10.0},
            prices={
                "AAA": {"2026-03-02": 10.0, "2026-03-03": 11.0},
                # Priced today, absent yesterday: money, but not return.
                "BBB": {"2026-03-03": 20.0},
                "SPY": {"2026-03-02": 500.0, "2026-03-03": 505.0},
            },
        )

        out = trend_series(session, user_id="u1")

        assert out.points[-1].outside_segment == 1

    def test_a_basket_covering_everything_priced_excludes_nobody(self):
        session = _engine()
        _seed(
            session,
            holdings={"AAA": 100.0, "BBB": 10.0},
            prices={
                "AAA": {"2026-03-02": 10.0, "2026-03-03": 11.0},
                "BBB": {"2026-03-02": 20.0, "2026-03-03": 20.0},
                "SPY": {"2026-03-02": 500.0, "2026-03-03": 505.0},
            },
        )

        out = trend_series(session, user_id="u1")

        assert out.points[-1].outside_segment == 0

    def test_no_segment_means_no_count_rather_than_a_count_of_zero(self):
        """`0` would assert the basket excluded nobody. There is no basket.

        This is the assertion the other two cannot make: both of them have
        a segment, so an implementation that always reports a number
        satisfies them.
        """
        session = _engine()
        _seed(
            session,
            holdings={"AAA": 100.0},
            prices={
                "AAA": {"2026-03-02": 10.0, "2026-03-03": 11.0},
                "SPY": {"2026-03-02": 500.0, "2026-03-03": 505.0},
            },
        )

        out = trend_series(session, user_id="u1")

        assert out.points[0].segment is None
        assert out.points[0].outside_segment is None


class TestADayWithNothingToMeasureAgainst:
    """A drawn day whose basket is empty leaves the series, end to end.

    Both days carry a priced holding, so both survive the `drawn` filter,
    but they price DIFFERENT holdings -- the intersection is empty and
    there is no return to plot. The vertical axis is the cumulative
    return, so such a day has no height and cannot be a point.

    Every other fixture here plots every drawn day, which makes indexing
    the points by drawn ordinal indistinguishable from indexing them by
    their own day.
    """

    def _out(self):
        session = _engine()
        _seed(
            session,
            holdings={"AAA": 100.0, "BBB": 10.0},
            prices={
                "AAA": {"2026-03-02": 10.0, "2026-03-03": 11.0},
                "BBB": {"2026-03-04": 20.0, "2026-03-05": 22.0},
                "SPY": {
                    "2026-03-02": 500.0,
                    "2026-03-03": 505.0,
                    "2026-03-04": 510.0,
                    "2026-03-05": 515.0,
                },
            },
        )
        return trend_series(session, user_id="u1")

    def test_the_unmeasurable_day_is_not_a_point(self):
        assert [p.day for p in self._out().points] == [
            dt.date(2026, 3, 2),
            dt.date(2026, 3, 3),
            dt.date(2026, 3, 5),
        ]

    def test_the_next_point_keeps_its_own_amount(self):
        # 03-05 is 10 * 22. Reading 03-04's 200 here would be the shift.
        assert self._out().points[-1].value == pytest.approx(220.0)

    def test_the_next_point_follows_a_break(self):
        last = self._out().points[-1]

        assert last.break_before is True
        assert last.segment is None


class TestSeriesFromTheDatabase:
    def test_a_quiet_portfolio_tracks_its_own_price_move(self):
        session = _engine()
        _seed(
            session,
            holdings={"AAA": 100.0},
            prices={
                "AAA": {"2026-03-02": 10.0, "2026-03-03": 11.0},
                "SPY": {"2026-03-02": 500.0, "2026-03-03": 505.0},
            },
        )

        out = trend_series(session, user_id="u1")

        assert out.portfolio_return == pytest.approx(10.0)
        assert out.benchmark_returns["SPY"] == pytest.approx(1.0)
        assert out.excess_pp["SPY"] == pytest.approx(9.0)
        assert out.start == dt.date(2026, 3, 2)
        assert out.end == dt.date(2026, 3, 3)
        assert [p.day for p in out.points] == [dt.date(2026, 3, 2), dt.date(2026, 3, 3)]

    def test_a_day_the_benchmark_cannot_price_is_dropped_from_both_lines(self):
        """Both, not just the portfolio.

        On 03-03 the portfolio is perfectly priced and SPY is not. Keeping
        that day for the portfolio and dropping it for the benchmark leaves
        the two chained over different periods while the headline says they
        cover one -- and nothing on screen would contradict it.

        Asserting only that the portfolio skipped the day passes an
        implementation that drops it from one side.
        """
        session = _engine()
        _seed(
            session,
            holdings={"AAA": 100.0},
            prices={
                "AAA": {"2026-03-02": 10.0, "2026-03-03": 20.0, "2026-03-04": 11.0},
                "SPY": {"2026-03-02": 500.0, "2026-03-04": 505.0},   # 03-03 missing
            },
        )

        out = trend_series(session, user_id="u1")

        assert [p.day for p in out.points] == [dt.date(2026, 3, 2), dt.date(2026, 3, 4)]
        # The 10 -> 20 -> 11 excursion is not credited: 03-03 is not a day
        # this page can compare, so the move measured is 10 -> 11.
        assert out.portfolio_return == pytest.approx(10.0)
        assert out.benchmark_returns["SPY"] == pytest.approx(1.0)
        assert out.skipped_days == 1

    def test_a_purchase_on_a_dropped_day_still_counts_as_a_flow(self):
        """The gap must not launder a deposit into performance.

        03-03 cannot be compared (no SPY), so 03-02 and 03-04 form one
        segment. The 50 shares bought on 03-03 are inflow, not gain: drop
        the flow when dropping the day and the bridge reports the deposit
        as a 50% rise.
        """
        session = _engine()
        _seed(
            session,
            holdings={"AAA": 150.0},                       # 100 held, 50 bought
            prices={
                "AAA": {"2026-03-02": 10.0, "2026-03-03": 10.0, "2026-03-04": 10.0},
                "SPY": {"2026-03-02": 500.0, "2026-03-04": 500.0},
            },
            trades=[("AAA", TradeAction.buy, 50.0, 10.0, "2026-03-03")],
        )

        out = trend_series(session, user_id="u1")

        # 1000 -> 1500 with 500 of it deposited, on a flat price.
        assert out.portfolio_return == pytest.approx(0.0)
        assert out.skipped_days == 1

    def test_the_fee_on_a_trade_stays_out_of_the_flow(self):
        """The only layer where `fees` is even visible.

        The pure functions take values and flows and never see the column,
        so this is where the convention chosen in group 1 is actually
        observable. Adding the fee to the flow would subtract it twice --
        once as cash that never became shares, once as a phantom outflow --
        and print a loss on a flat day.
        """
        session = _engine()
        _seed(
            session,
            holdings={"AAA": 150.0},
            prices={
                "AAA": {"2026-03-02": 10.0, "2026-03-03": 10.0},
                "SPY": {"2026-03-02": 500.0, "2026-03-03": 500.0},
            },
            trades=[("AAA", TradeAction.buy, 50.0, 10.0, "2026-03-03")],
        )
        # Give that trade a fee.
        from sqlmodel import select as _select

        trade = session.exec(_select(Trade)).first()
        trade.fees = 20.0
        session.add(trade)
        session.commit()

        out = trend_series(session, user_id="u1")

        assert out.portfolio_return == pytest.approx(0.0)

    def test_no_benchmark_prices_reports_them_and_still_draws(self):
        """This assertion used to be the opposite, and the reversal is the
        point of the change that introduced a second benchmark.

        With one benchmark, "SPY has no prices" and "there is nothing to
        draw" were the same situation, so returning an empty series was
        defensible. With two, an absent benchmark must not take the other
        one -- nor the portfolio's own curve -- down with it, and the
        degenerate case where BOTH are absent has to behave the same way
        or the rule is really "sometimes we blank the page".

        `TestTwoBenchmarks` covers the partial case; this pins the total
        one at the spot the old expectation lived, so the reversal is
        visible in the history rather than looking like a deleted test.
        """
        session = _engine()
        _seed(
            session,
            holdings={"AAA": 100.0},
            prices={"AAA": {"2026-03-02": 10.0, "2026-03-03": 11.0}},   # no SPY, no QQQ
        )

        out = trend_series(session, user_id="u1")

        assert sorted(out.unavailable_benchmarks) == ["QQQ", "SPY"]
        assert out.benchmarks == ()
        assert [p.day for p in out.points] == [
            dt.date(2026, 3, 2),
            dt.date(2026, 3, 3),
        ]
        assert out.start == dt.date(2026, 3, 2)
        assert out.portfolio_return == pytest.approx(10.0)


class TestFlowsSurviveAnUnpricedTradeDay:
    def test_a_buy_on_a_day_the_ticker_had_no_price_is_still_a_flow(self):
        """The narrow case where a deposit can still read as performance.

        03-03 is dropped (no SPY), so 03-02 and 03-04 form one segment, and
        AAA is priced on both ends so it IS in that basket. The 50 shares
        bought on 03-03 -- a day AAA itself had no price -- arrive inside
        the segment. If the flow is only recorded for tickers priced on the
        trade date, it is lost, and the deposit is credited as a 50% gain
        on a flat price.
        """
        session = _engine()
        _seed(
            session,
            holdings={"AAA": 150.0},                      # 100 held, 50 bought
            prices={
                # AAA has no price on 03-03, the day it trades.
                "AAA": {"2026-03-02": 10.0, "2026-03-04": 10.0},
                "SPY": {"2026-03-02": 500.0, "2026-03-04": 500.0},
            },
            trades=[("AAA", TradeAction.buy, 50.0, 10.0, "2026-03-03")],
        )

        out = trend_series(session, user_id="u1")

        assert out.portfolio_return == pytest.approx(0.0)


class TestDerivedOnRead:
    def test_backfilling_a_price_changes_the_answer_and_the_excluded_count(self):
        """Nothing is stored, so a late price fixes its own day.

        BBB is held and unpriced, so it is excluded and the return is AAA's
        alone. Supplying BBB's prices afterwards has to change both the
        series and the count -- a materialised series would keep answering
        with the old number and say nothing about being stale.

        The count is the only observable difference between "excluded it"
        and "counted it as zero": both produce an identical curve.
        """
        from app.services.prices import upsert_prices

        session = _engine()
        _seed(
            session,
            holdings={"AAA": 100.0, "BBB": 10.0},
            prices={
                "AAA": {"2026-03-02": 10.0, "2026-03-03": 11.0},
                "SPY": {"2026-03-02": 500.0, "2026-03-03": 505.0},
            },
        )

        before = trend_series(session, user_id="u1")
        assert before.excluded_positions == 1
        assert before.portfolio_return == pytest.approx(10.0)

        upsert_prices(
            session,
            [
                ("BBB", dt.date(2026, 3, 2), 100.0),
                ("BBB", dt.date(2026, 3, 3), 100.0),
            ],
        )
        after = trend_series(session, user_id="u1")

        assert after.excluded_positions == 0
        # BBB is flat and worth 1000 against AAA's 1000, halving the move.
        assert after.portfolio_return == pytest.approx(5.0)

    def test_nothing_excluded_reports_zero(self):
        session = _engine()
        _seed(
            session,
            holdings={"AAA": 100.0},
            prices={
                "AAA": {"2026-03-02": 10.0, "2026-03-03": 11.0},
                "SPY": {"2026-03-02": 500.0, "2026-03-03": 505.0},
            },
        )

        out = trend_series(session, user_id="u1")

        assert out.excluded_positions == 0
        assert out.excluded_value == pytest.approx(0.0)


class TestTheWindowIsBounded:
    def test_prices_from_before_the_window_are_not_drawn(self):
        """Seeded with a PRIOR-YEAR price on purpose.

        The bound and "every price we hold" describe the same span on
        today's production data, where prices begin 2026-01-02 -- so a
        fixture drawn from that data cannot tell a bounded query from an
        unbounded one. This one puts a price in the previous December,
        where the two answers differ.
        """
        session = _engine()
        _seed(
            session,
            holdings={"AAA": 100.0},
            prices={
                "AAA": {"2025-12-30": 5.0, "2026-03-02": 10.0, "2026-03-03": 11.0},
                "SPY": {"2025-12-30": 400.0, "2026-03-02": 500.0, "2026-03-03": 505.0},
            },
        )

        out = trend_series(session, user_id="u1")

        assert out.start == dt.date(2026, 3, 2)
        assert [p.day for p in out.points] == [dt.date(2026, 3, 2), dt.date(2026, 3, 3)]
        # Had December been included the doubling from 5 to 10 would swamp it.
        assert out.portfolio_return == pytest.approx(10.0)

    def test_the_caller_can_widen_the_window(self):
        session = _engine()
        _seed(
            session,
            holdings={"AAA": 100.0},
            prices={
                "AAA": {"2025-12-30": 5.0, "2026-03-02": 10.0},
                "SPY": {"2025-12-30": 400.0, "2026-03-02": 500.0},
            },
        )

        out = trend_series(session, user_id="u1", since=dt.date(2025, 1, 1))

        assert out.start == dt.date(2025, 12, 30)
        assert out.portfolio_return == pytest.approx(100.0)


#: lots, their trades, their prices. Named so the two cases below can pin
#: the number rather than only pinning that it does not move.
QUERIES_PER_SERIES = 3


class TestQueryCount:
    """Count statements, never time them.

    On sqlite and on localhost a round trip costs nothing, so a per-day
    price lookup keeps every local timing green and only shows up against
    a hosted database as "it feels slow". That is exactly how a 46-query
    positions list shipped here once.
    """

    @staticmethod
    def _selects_during(session, fn):
        from sqlalchemy import event

        engine = session.get_bind()
        seen = []

        def before(conn, cursor, statement, params, context, executemany):
            if statement.lstrip().lower().startswith("select"):
                seen.append(statement)

        event.listen(engine, "before_cursor_execute", before)
        try:
            fn()
        finally:
            event.remove(engine, "before_cursor_execute", before)
        return len(seen)

    def _series(self, *, trading_days: int, tickers: int):
        session = _engine()
        days = [f"2026-03-{d:02d}" for d in range(1, 1 + trading_days)]
        holdings = {f"T{i}": 100.0 for i in range(tickers)}
        prices = {t: {d: 10.0 for d in days} for t in holdings}
        prices["SPY"] = {d: 500.0 for d in days}
        # Both benchmarks, so the guard covers the set that ships. A
        # fixture carrying one benchmark cannot tell "one query for
        # all tickers" from "one query per benchmark".
        prices["QQQ"] = {d: 400.0 for d in days}
        _seed(session, holdings=holdings, prices=prices)
        return session

    def test_statement_count_does_not_grow_with_the_window(self):
        short = self._series(trading_days=5, tickers=2)
        long = self._series(trading_days=25, tickers=2)

        a = self._selects_during(short, lambda: trend_series(short, user_id="u1"))
        b = self._selects_during(long, lambda: trend_series(long, user_id="u1"))

        assert a == b, f"{a} selects over 5 days, {b} over 25"
        # The constant itself, not merely that the two agree: a regression
        # to five statements each would satisfy `a == b` and say nothing.
        assert a == QUERIES_PER_SERIES

    def test_statement_count_does_not_grow_with_the_lot_count(self):
        few = self._series(trading_days=5, tickers=2)
        many = self._series(trading_days=5, tickers=12)

        a = self._selects_during(few, lambda: trend_series(few, user_id="u1"))
        b = self._selects_during(many, lambda: trend_series(many, user_id="u1"))

        assert a == b, f"{a} selects for 2 lots, {b} for 12"
        assert a == QUERIES_PER_SERIES


class TestParsingTheSlice:
    """One key carrying a prefixed value, not two keys.

    Two keys would make "both set at once" a representable state needing a
    precedence rule, and a precedence rule is something a reader gets
    wrong. One key rules it out in the type.

    Every branch gets its own case. A ternary, a `??` and an optional
    argument are all branches, and this repository has shipped a
    two-armed conditional where only one arm was ever executed.
    """

    def test_the_default_is_everything(self):
        assert parse_slice(None) == Slice(kind="all", value=None)

    def test_all_is_spelled_out_too(self):
        assert parse_slice("all") == Slice(kind="all", value=None)

    def test_an_account_carries_its_name(self):
        assert parse_slice("acct:Roth IRA") == Slice(kind="account", value="Roth IRA")

    def test_a_bucket_carries_its_slug(self):
        assert parse_slice("bucket:china") == Slice(kind="bucket", value="china")

    def test_a_name_containing_a_colon_survives(self):
        # Split once, not on every colon: account names are free text.
        assert parse_slice("acct:A:B") == Slice(kind="account", value="A:B")

    def test_nonsense_falls_back_to_everything(self):
        """A stale bookmark must not become an error page.

        The URL is external input. Raising here would turn a renamed
        account into a 500 for whoever still has the old link.
        """
        for raw in ["", "acct:", "bucket:", "wat", "wat:china", "acct"]:
            assert parse_slice(raw) == Slice(kind="all", value=None), raw


class TestSlicing:
    """The fixture puts ONE ticker in TWO accounts on purpose.

    That is production's shape -- six tickers are held twice -- and it is
    what separates slicing by lot from slicing by ticker. A bucket holds
    tickers, so a bucket slice must pull BOTH lots; an account slice must
    pull only one of them.
    """

    def _both_accounts(self):
        session = _engine()
        _seed_multi(
            session,
            accounts={
                "Roth IRA": {"KWEB": 100.0},
                "Chase": {"KWEB": 100.0, "AAA": 100.0},
            },
            prices={
                "KWEB": {"2026-03-02": 10.0, "2026-03-03": 20.0},   # doubles
                "AAA": {"2026-03-02": 10.0, "2026-03-03": 10.0},    # flat
                "SPY": {"2026-03-02": 500.0, "2026-03-03": 505.0},
            },
        )
        return session

    def test_an_account_slice_covers_only_that_account(self):
        session = self._both_accounts()

        out = trend_series(session, user_id="u1", slice=Slice("account", "Roth IRA"))

        # Roth holds only KWEB, which doubled.
        assert out.portfolio_return == pytest.approx(100.0)
        # The benchmark is unchanged by slicing.
        assert out.benchmark_returns["SPY"] == pytest.approx(1.0)

    def test_a_bucket_slice_pulls_the_ticker_from_every_account(self):
        session = self._both_accounts()
        from app.models import TickerBucket

        session.add(TickerBucket(ticker="KWEB", bucket="china"))
        session.commit()

        out = trend_series(session, user_id="u1", slice=Slice("bucket", "china"))

        # Both KWEB lots, both doubling. Matching by lot instead of by
        # ticker would take one of them and still report 100%, so the
        # count is asserted as well.
        assert out.portfolio_return == pytest.approx(100.0)
        assert out.excluded_positions == 0
        assert len(out.points) == 2

    def test_slicing_narrows_what_the_whole_portfolio_would_say(self):
        """The control: unsliced, the flat AAA lot drags the number down.

        Without this, "the account slice returns 100%" is consistent with
        slicing being ignored entirely on a fixture where everything
        doubles.
        """
        session = self._both_accounts()

        whole = trend_series(session, user_id="u1")

        assert whole.portfolio_return == pytest.approx(66.66666, rel=1e-4)
        assert whole.portfolio_return != pytest.approx(100.0)

    def test_an_unknown_account_yields_an_empty_series_not_the_whole_portfolio(self):
        """Falling back to everything here would be a lie, not a kindness.

        `parse_slice` falls back for MALFORMED input, which is a parsing
        concern. A well-formed name that matches nothing is a different
        thing: answering with the whole portfolio would label another
        number with this account's name.
        """
        session = self._both_accounts()

        out = trend_series(session, user_id="u1", slice=Slice("account", "Nope"))

        assert out.points == ()
        assert out.portfolio_return == pytest.approx(0.0)

    def test_a_small_slice_makes_the_basket_small_enough_to_empty(self):
        """The same rule as group 1, but where it actually bites.

        One unpriced holding is noise across the whole portfolio and half
        of a two-ticker bucket. When both go unpriced the basket is empty
        and the segment is undefined -- drawing it flat would assert those
        days were quiet.
        """
        session = _engine()
        _seed_multi(
            session,
            accounts={"Chase": {"KWEB": 100.0, "MCHI": 100.0, "AAA": 100.0}},
            prices={
                # Both China names go unpriced on 03-03.
                "KWEB": {"2026-03-02": 10.0, "2026-03-04": 12.0},
                "MCHI": {"2026-03-02": 10.0, "2026-03-04": 12.0},
                "AAA": {"2026-03-02": 10.0, "2026-03-03": 10.0, "2026-03-04": 10.0},
                "SPY": {
                    "2026-03-02": 500.0,
                    "2026-03-03": 500.0,
                    "2026-03-04": 505.0,
                },
            },
        )
        from app.models import TickerBucket

        session.add(TickerBucket(ticker="KWEB", bucket="china"))
        session.add(TickerBucket(ticker="MCHI", bucket="china"))
        session.commit()

        out = trend_series(session, user_id="u1", slice=Slice("bucket", "china"))

        # 03-03 carries no China price at all: it is not drawn, and the
        # 20% move from 03-02 to 03-04 is measured across the gap.
        assert [p.day for p in out.points] == [dt.date(2026, 3, 2), dt.date(2026, 3, 4)]
        assert out.skipped_days == 1
        assert out.portfolio_return == pytest.approx(20.0)


class TestBreaksAreMarked:
    def test_a_point_after_a_dropped_day_says_the_line_breaks_before_it(self):
        """The client cannot infer this from the dates.

        Trading days are not contiguous calendar days, so a two-day jump
        between points is a weekend as often as it is a dropped day. The
        design said breaks would show as "gaps in the array", which is not
        observable from outside -- the series has to say so.
        """
        session = _engine()
        _seed(
            session,
            holdings={"AAA": 100.0},
            prices={
                "AAA": {"2026-03-02": 10.0, "2026-03-03": 10.0, "2026-03-04": 11.0},
                # 03-03 has an AAA price but no SPY price, so it drops.
                "SPY": {"2026-03-02": 500.0, "2026-03-04": 505.0},
            },
        )

        out = trend_series(session, user_id="u1")

        assert [p.day for p in out.points] == [dt.date(2026, 3, 2), dt.date(2026, 3, 4)]
        assert [p.break_before for p in out.points] == [False, True]

    def test_consecutive_drawn_days_are_not_marked_as_breaks(self):
        """Including across a weekend, which is not a break.

        06-03 is a Friday and 06-06 the following Monday: three calendar
        days apart, no trading day between them, nothing dropped. Marking
        that as a break would put a gap in the line every week.
        """
        session = _engine()
        _seed(
            session,
            holdings={"AAA": 100.0},
            prices={
                "AAA": {"2026-06-05": 10.0, "2026-06-08": 11.0},
                "SPY": {"2026-06-05": 500.0, "2026-06-08": 505.0},
            },
        )

        out = trend_series(session, user_id="u1")

        assert [p.break_before for p in out.points] == [False, False]


class TestTwoBenchmarks:
    """SPY and QQQ together, and what happens when one of them is missing.

    The whole group turns on ONE ordering: `available` is filtered BEFORE
    the day-set intersection, never after. Intersecting first and filtering
    second makes a benchmark that carries no prices at all empty `drawn`
    entirely -- taking the portfolio's own curve down with it, which is the
    one outcome this page must never produce.
    """

    def test_a_benchmark_with_no_prices_at_all_is_reported_unavailable(self):
        session = _engine()
        _seed(
            session,
            holdings={"AAA": 100.0},
            prices={
                "AAA": {"2026-03-02": 10.0, "2026-03-03": 11.0},
                "SPY": {"2026-03-02": 500.0, "2026-03-03": 505.0},
                # QQQ: not a single row.
            },
        )

        out = trend_series(session, user_id="u1")

        assert out.unavailable_benchmarks == ("QQQ",)
        assert out.benchmarks == ("SPY",)

    def test_a_benchmark_absent_for_the_whole_window_does_not_empty_the_chart(self):
        """The degenerate path C4 exists for.

        Filtering after intersecting would leave `drawn` empty -- and the
        symptom is not "one line missing" but a blank page, because the
        portfolio's own curve is chained over the same day set.

        Asserting only `unavailable_benchmarks` would pass that broken
        implementation: it reports QQQ missing and draws nothing.
        """
        session = _engine()
        _seed(
            session,
            holdings={"AAA": 100.0},
            prices={
                "AAA": {"2026-03-02": 10.0, "2026-03-03": 11.0},
                "SPY": {"2026-03-02": 500.0, "2026-03-03": 505.0},
            },
        )

        out = trend_series(session, user_id="u1")

        assert [p.day for p in out.points] == [
            dt.date(2026, 3, 2),
            dt.date(2026, 3, 3),
        ]
        assert all(set(p.benchmarks) == {"SPY"} for p in out.points)
        assert set(out.benchmark_returns) == {"SPY"}
        assert set(out.excess_pp) == {"SPY"}
        assert out.portfolio_return == pytest.approx(10.0)

    def test_both_benchmarks_absent_still_draws_the_portfolio(self):
        """One step further than the case above.

        With neither benchmark priced there is nothing to compare against,
        but "how did I do" is still answerable and is most of why the page
        exists. An empty `available` must intersect to the portfolio's own
        days, not to nothing.
        """
        session = _engine()
        _seed(
            session,
            holdings={"AAA": 100.0},
            prices={"AAA": {"2026-03-02": 10.0, "2026-03-03": 11.0}},
        )

        out = trend_series(session, user_id="u1")

        assert [p.day for p in out.points] == [
            dt.date(2026, 3, 2),
            dt.date(2026, 3, 3),
        ]
        assert all(p.benchmarks == {} for p in out.points)
        assert out.benchmark_returns == {}
        assert out.excess_pp == {}
        assert sorted(out.unavailable_benchmarks) == ["QQQ", "SPY"]
        assert out.portfolio_return == pytest.approx(10.0)

    def test_a_day_only_one_benchmark_can_price_is_dropped_from_all_three(self):
        """The three-way intersection.

        On 03-03 the basket is perfectly priced and so is SPY; only QQQ is
        missing. Keeping the day would chain the portfolio and SPY over
        three days while QQQ covers two, and the headline would still claim
        both excess figures describe one period.

        The 10 -> 20 -> 11 excursion on 03-03 is the tell: an
        implementation that keeps the day reports a very different number.
        """
        session = _engine()
        _seed(
            session,
            holdings={"AAA": 100.0},
            prices={
                "AAA": {"2026-03-02": 10.0, "2026-03-03": 20.0, "2026-03-04": 11.0},
                "SPY": {"2026-03-02": 500.0, "2026-03-03": 501.0, "2026-03-04": 505.0},
                "QQQ": {"2026-03-02": 400.0, "2026-03-04": 404.0},   # 03-03 missing
            },
        )

        out = trend_series(session, user_id="u1")

        assert [p.day for p in out.points] == [dt.date(2026, 3, 2), dt.date(2026, 3, 4)]
        assert out.portfolio_return == pytest.approx(10.0)
        assert out.benchmark_returns["SPY"] == pytest.approx(1.0)
        assert out.benchmark_returns["QQQ"] == pytest.approx(1.0)
        # Same number of points on every line, which is what "one day set"
        # means once it is observable.
        assert all(set(p.benchmarks) == {"SPY", "QQQ"} for p in out.points)

    def test_the_origin_moves_past_a_day_one_benchmark_cannot_price(self):
        session = _engine()
        _seed(
            session,
            holdings={"AAA": 100.0},
            prices={
                "AAA": {"2026-03-02": 10.0, "2026-03-03": 10.0, "2026-03-04": 11.0},
                "SPY": {"2026-03-02": 500.0, "2026-03-03": 500.0, "2026-03-04": 505.0},
                "QQQ": {"2026-03-03": 400.0, "2026-03-04": 404.0},   # 03-02 missing
            },
        )

        out = trend_series(session, user_id="u1")

        assert out.start == dt.date(2026, 3, 3)
        assert out.points[0].portfolio == pytest.approx(0.0)
        assert out.points[0].benchmarks["SPY"] == pytest.approx(0.0)
        assert out.points[0].benchmarks["QQQ"] == pytest.approx(0.0)

    def test_excess_is_computed_against_each_benchmark_separately(self):
        """Two excess figures that must not collapse into one.

        Deliberately opposite in sign: the portfolio beats SPY and loses to
        QQQ. A single `excess_pp`, or one computed against whichever
        benchmark happens to be first, cannot produce both.
        """
        session = _engine()
        _seed(
            session,
            holdings={"AAA": 100.0},
            prices={
                "AAA": {"2026-03-02": 10.0, "2026-03-03": 11.0},    # +10%
                "SPY": {"2026-03-02": 100.0, "2026-03-03": 105.0},  # +5%
                "QQQ": {"2026-03-02": 100.0, "2026-03-03": 120.0},  # +20%
            },
        )

        out = trend_series(session, user_id="u1")

        assert out.excess_pp["SPY"] == pytest.approx(5.0)
        assert out.excess_pp["QQQ"] == pytest.approx(-10.0)


class TestWhichBenchmarkCostTheDay:
    """Attribution for the days that were not drawn.

    With one benchmark a total was enough -- there was only one thing the
    missing price could belong to. With two, one benchmark's data problem
    shortens the whole chart, and a bare "N days not drawn" leaves the
    owner with nothing to act on: they cannot tell which ticker to go and
    backfill.

    This count is a DIFFERENT measure from `skipped_days` and the two are
    not meant to agree. `skipped_days` includes days lost to an empty
    basket, and one day missing both benchmarks is counted once against
    each here. Anyone who adds them up and expects the total is reading
    two different questions as one.
    """

    def test_days_lost_to_one_benchmark_are_attributed_to_it(self):
        session = _engine()
        _seed(
            session,
            holdings={"AAA": 100.0},
            prices={
                "AAA": {f"2026-03-{d:02d}": 10.0 for d in range(2, 8)},
                "SPY": {f"2026-03-{d:02d}": 500.0 for d in range(2, 8)},
                # Priced on 03-02 and 03-03 only: 4 days lost to QQQ.
                "QQQ": {"2026-03-02": 400.0, "2026-03-03": 400.0},
            },
        )

        out = trend_series(session, user_id="u1")

        assert out.missing_benchmark_days["QQQ"] == 4
        assert out.missing_benchmark_days["SPY"] == 0

    def test_days_lost_to_an_empty_basket_are_attributed_to_nobody(self):
        """The negative branch, and the one a naive count gets wrong.

        03-04 and 03-05 have both benchmarks priced and NO holding priced.
        They are not drawn, but no benchmark is at fault, and reporting
        them against one would send the owner to backfill a price that is
        already there.
        """
        session = _engine()
        _seed(
            session,
            holdings={"AAA": 100.0},
            prices={
                "AAA": {"2026-03-02": 10.0, "2026-03-03": 11.0, "2026-03-06": 12.0},
                "SPY": {
                    "2026-03-02": 500.0, "2026-03-03": 505.0,
                    "2026-03-04": 506.0, "2026-03-05": 507.0, "2026-03-06": 510.0,
                },
                "QQQ": {
                    "2026-03-02": 400.0, "2026-03-03": 404.0,
                    "2026-03-04": 405.0, "2026-03-05": 406.0, "2026-03-06": 408.0,
                },
            },
        )

        out = trend_series(session, user_id="u1")

        assert out.skipped_days == 2
        assert out.missing_benchmark_days == {"SPY": 0, "QQQ": 0}

    def test_a_day_with_no_basket_and_no_benchmark_is_charged_to_nobody(self):
        """The input that actually separates the two windows.

        The case above does not: its unpriced-basket days carry both
        benchmark prices, so counting over every day and counting over
        days-with-a-basket give the same answer, and a probe swapping one
        for the other stays green.

        Here 03-04 has NO holding priced AND no QQQ price. Counting over
        every day charges QQQ for it; counting over days with a basket does
        not -- and not charging it is right, because the day was already
        lost before any benchmark was consulted.
        """
        session = _engine()
        _seed(
            session,
            holdings={"AAA": 100.0},
            prices={
                "AAA": {"2026-03-02": 10.0, "2026-03-03": 11.0},   # nothing on 03-04
                "SPY": {"2026-03-02": 500.0, "2026-03-03": 505.0, "2026-03-04": 510.0},
                "QQQ": {"2026-03-02": 400.0, "2026-03-03": 404.0},  # 03-04 missing
            },
        )

        out = trend_series(session, user_id="u1")

        assert out.missing_benchmark_days == {"SPY": 0, "QQQ": 0}

    def test_a_day_missing_both_counts_against_both_and_does_not_sum(self):
        """Pins that the two measures are deliberately different.

        One day, both benchmarks unpriced, basket fine. Each benchmark is
        charged for it, so the attributions total 2 while exactly 1 day was
        skipped. An implementation that made these agree -- by charging the
        day to one benchmark, or by reporting a share of the total --
        would answer "which price should I go and add" wrongly.
        """
        session = _engine()
        _seed(
            session,
            holdings={"AAA": 100.0},
            prices={
                "AAA": {"2026-03-02": 10.0, "2026-03-03": 11.0, "2026-03-04": 12.0},
                "SPY": {"2026-03-02": 500.0, "2026-03-04": 505.0},   # 03-03 missing
                "QQQ": {"2026-03-02": 400.0, "2026-03-04": 404.0},   # 03-03 missing
            },
        )

        out = trend_series(session, user_id="u1")

        assert out.missing_benchmark_days == {"SPY": 1, "QQQ": 1}
        assert out.skipped_days == 1
        assert sum(out.missing_benchmark_days.values()) != out.skipped_days

    def test_a_benchmark_dropped_entirely_is_not_also_reported_as_missing_days(self):
        """Otherwise the page says the same thing twice, in two dialects.

        QQQ has no prices at all, so it is already reported as unavailable.
        Also charging it with "missing on 3 days" invites backfilling three
        days when what is needed is the whole series.
        """
        session = _engine()
        _seed(
            session,
            holdings={"AAA": 100.0},
            prices={
                "AAA": {"2026-03-02": 10.0, "2026-03-03": 11.0, "2026-03-04": 12.0},
                "SPY": {"2026-03-02": 500.0, "2026-03-03": 505.0, "2026-03-04": 510.0},
            },
        )

        out = trend_series(session, user_id="u1")

        assert out.unavailable_benchmarks == ("QQQ",)
        assert "QQQ" not in out.missing_benchmark_days
        assert out.missing_benchmark_days == {"SPY": 0}


# --------------------------------------------------------------------------
# A period's return covers the positions held DURING it, not the ones still
# held today. The lot query used to filter `status == active`, so a position
# closed inside the window contributed nothing -- not to its last segment,
# but to its market value and its flows on every historical day. Marking a
# lot closed rewrote the curve retroactively.
#
# On production data that reported Roth IRA at +39.42% where the answer
# is +4.78%: the only holding that survived to today was a 3x leveraged ETF,
# and its daily moves were compounded as if they were the whole account.
#
# The fixtures below are built so the two implementations DISAGREE. The
# surviving holding is deliberately FLAT and the closed one moves -- on a
# fixture where both move, a filtered series and an unfiltered one produce
# different numbers that are both plausible, and no assertion can say which
# one it is looking at.
# --------------------------------------------------------------------------

D1, D2, D3 = "2026-03-02", "2026-03-03", "2026-03-04"


def _close_lot(session, ticker):
    """Mark a seeded lot closed. `_seed` has no status parameter, and every
    lot it makes is active by default."""
    from sqlmodel import select

    from app.models import Lot, LotStatus

    lot = session.exec(select(Lot).where(Lot.ticker == ticker)).one()
    lot.status = LotStatus.closed
    session.add(lot)
    session.commit()
    return lot


def _flat_survivor_and_closed_loser(session):
    """AAA flat all three days; BBB bought on D1 and sold at a loss on D2.

    With the lot set filtered to active, only AAA is measured and the series
    is 0%. BBB's own segment is -10%, so the two answers cannot be confused.
    """
    _seed(
        session,
        holdings={"AAA": 100.0, "BBB": 0.0},
        prices={
            "AAA": {D1: 10.0, D2: 10.0, D3: 10.0},
            "BBB": {D1: 10.0, D2: 8.0, D3: 8.0},
            "SPY": {D1: 500.0, D2: 500.0, D3: 500.0},
            "QQQ": {D1: 400.0, D2: 400.0, D3: 400.0},
        },
        trades=[
            ("BBB", TradeAction.buy, 100.0, 10.0, D1),
            ("BBB", TradeAction.sell, 100.0, 8.0, D2),
        ],
    )
    _close_lot(session, "BBB")


class TestTheWindowCoversPositionsHeldDuringIt:
    def test_a_position_opened_and_closed_inside_the_window_is_measured(self):
        session = _engine()
        _flat_survivor_and_closed_loser(session)

        out = trend_series(session, user_id="u1")

        # D1 close: AAA 1000 + BBB 1000. D2 close: AAA 1000 + BBB 0, with
        # 800 of it having left as a sale -- so 200 of value was lost on a
        # 2000 opening. The surviving holding never moved.
        #
        # Asserted on the RETURN, not on a lot count: "the query now
        # returns more rows" says nothing about whether those rows reached
        # the numerator and the denominator.
        assert out.portfolio_return == pytest.approx(-10.0)

    def test_closing_a_lot_does_not_change_the_historical_curve(self):
        before = _engine()
        _seed(
            before,
            holdings={"AAA": 100.0, "BBB": 0.0},
            prices={
                "AAA": {D1: 10.0, D2: 10.0, D3: 10.0},
                "BBB": {D1: 10.0, D2: 8.0, D3: 8.0},
                "SPY": {D1: 500.0, D2: 500.0, D3: 500.0},
                "QQQ": {D1: 400.0, D2: 400.0, D3: 400.0},
            },
            trades=[
                ("BBB", TradeAction.buy, 100.0, 10.0, D1),
                ("BBB", TradeAction.sell, 100.0, 8.0, D2),
            ],
        )
        after = _engine()
        _flat_survivor_and_closed_loser(after)

        open_series = trend_series(before, user_id="u1")
        closed_series = trend_series(after, user_id="u1")

        # Day by day, not just the headline: a filtered implementation can
        # land on the same final number by coincidence while every interior
        # point differs.
        assert [p.day for p in closed_series.points] == [
            p.day for p in open_series.points
        ]
        for shut, open_ in zip(closed_series.points, open_series.points):
            assert shut.portfolio == pytest.approx(open_.portfolio)
            assert shut.value == pytest.approx(open_.value)

    def test_a_holding_only_present_early_still_opens_the_curve(self):
        session = _engine()
        _seed(
            session,
            holdings={"LATE": 10.0, "EARLY": 0.0},
            prices={
                # The surviving holding has no price until D3, so on its own
                # the curve could not start before then.
                "LATE": {D3: 50.0},
                "EARLY": {D1: 10.0, D2: 11.0, D3: 11.0},
                "SPY": {D1: 500.0, D2: 500.0, D3: 500.0},
                "QQQ": {D1: 400.0, D2: 400.0, D3: 400.0},
            },
            trades=[("EARLY", TradeAction.sell, 100.0, 11.0, D2)],
        )
        _close_lot(session, "EARLY")

        out = trend_series(session, user_id="u1")

        assert out.start == dt.date.fromisoformat(D1)


# --------------------------------------------------------------------------
# What `excluded_value` is a measure OF.
#
# It used to be `current_shares * avg_cost` -- "what do these cost me
# today". That is right for a position still open and still unpriced, and
# zero for a closed one, both factors being zero. Once closed lots entered
# the lot set the page reported "N positions, $0.00" for positions that
# really did hold money during the window.
#
# The basis is now window-start baseline value (zero when there is no
# baseline row) PLUS in-window buys. One expression, no branch.
#
# EVERY fixture below is chosen so the candidate bases DISAGREE. On the
# real data all three candidates land within about 6% of each other --
# close enough that an implementation reading the wrong one cannot be told
# from one reading the right one.
# --------------------------------------------------------------------------


def _baseline(session, ticker, *, shares, price, as_of="2026-01-01"):
    from sqlmodel import select

    from app.models import AnnualBaseline, Lot

    lot = session.exec(select(Lot).where(Lot.ticker == ticker)).one()
    session.add(
        AnnualBaseline(
            user_id="u1",
            lot_id=lot.id,
            as_of_date=dt.date.fromisoformat(as_of),
            shares=shares,
            price_per_share=price,
            source="derived_close",
        )
    )
    session.commit()
    return lot


def _one_unpriced_lot(session, *, trades=()):
    """AAA carries the curve; GONE is never priced, so it is excluded.

    GONE's `avg_cost` is left at the seed default of 1.0 and its shares at
    0, which is what makes the old basis report 0.00 for it.
    """
    _seed(
        session,
        holdings={"AAA": 100.0, "GONE": 0.0},
        prices={
            "AAA": {D1: 10.0, D2: 10.0, D3: 10.0},
            "SPY": {D1: 500.0, D2: 500.0, D3: 500.0},
            "QQQ": {D1: 400.0, D2: 400.0, D3: 400.0},
        },
        trades=trades,
    )


class TestWhatExcludedValueMeasures:
    def test_a_baseline_plus_in_window_buys(self):
        session = _engine()
        _one_unpriced_lot(
            session, trades=[("GONE", TradeAction.buy, 100.0, 30.0, D2)]
        )
        _baseline(session, "GONE", shares=1000.0, price=10.0)

        out = trend_series(session, user_id="u1")

        # 1000 * 10 carried in, 100 * 30 added during the window. Taking
        # only the baseline reports 10000 and understates the position by
        # a quarter -- which is exactly what the first draft of this rule
        # did to a real lot.
        assert out.excluded_positions == 1
        assert out.excluded_value == pytest.approx(13000.0)

    def test_not_the_sale_proceeds(self):
        session = _engine()
        _one_unpriced_lot(
            session, trades=[("GONE", TradeAction.sell, 1000.0, 1.0, D2)]
        )
        _baseline(session, "GONE", shares=1000.0, price=10.0)

        out = trend_series(session, user_id="u1")

        # Carried in at 10000 and cleared for 1000. A proceeds basis reads
        # 1000 here; on production data the two bases sit within 6% of
        # each other and neither reading looks wrong.
        assert out.excluded_value == pytest.approx(10000.0)

    def test_no_baseline_falls_to_the_buys_alone(self):
        session = _engine()
        _one_unpriced_lot(
            session, trades=[("GONE", TradeAction.buy, 50.0, 50.0, D2)]
        )

        out = trend_series(session, user_id="u1")

        # The "zero plus" half of the one expression: a position opened
        # inside the window has no baseline row and is worth what went in.
        assert out.excluded_positions == 1
        assert out.excluded_value == pytest.approx(2500.0)


#: lots, their trades, their prices, AND the year-start baselines of the
#: excluded ones. Four rather than three because the baseline lookup only
#: runs when something is excluded -- so QUERIES_PER_SERIES above stays
#: honest for a fully priced portfolio, and this is its own number.
#:
#: The two cases below are NOT redundant with the two above. Those fixtures
#: price every holding, so `excluded` is empty and the baseline query never
#: executes: they passed unchanged after it was added, which is a pass that
#: proves nothing about it. Measured: 3 selects with nothing excluded, 4
#: with one excluded, 4 with twelve.
QUERIES_PER_SERIES_WITH_EXCLUDED = 4


class TestStatementCountCoversTheExcludedPath:
    @staticmethod
    def _series(*, excluded):
        session = _engine()
        holdings = {"AAA": 100.0}
        holdings.update({"X%d" % i: 0.0 for i in range(excluded)})
        _seed(
            session,
            holdings=holdings,
            prices={
                "AAA": {D1: 10.0, D2: 10.0, D3: 10.0},
                "SPY": {D1: 500.0, D2: 500.0, D3: 500.0},
                "QQQ": {D1: 400.0, D2: 400.0, D3: 400.0},
            },
            trades=[
                ("X%d" % i, TradeAction.buy, 10.0, 5.0, D2) for i in range(excluded)
            ],
        )
        for i in range(excluded):
            _baseline(session, "X%d" % i, shares=100.0, price=10.0)
        return session

    @staticmethod
    def _selects_during(session, call):
        from sqlalchemy import event

        seen = []
        engine = session.get_bind()

        def before(conn, cursor, statement, params, context, executemany):
            if statement.lstrip().lower().startswith("select"):
                seen.append(statement)

        event.listen(engine, "before_cursor_execute", before)
        try:
            call()
        finally:
            event.remove(engine, "before_cursor_execute", before)
        return len(seen)

    def test_the_baseline_lookup_does_not_grow_with_the_excluded_count(self):
        one = self._series(excluded=1)
        many = self._series(excluded=12)

        a = self._selects_during(one, lambda: trend_series(one, user_id="u1"))
        b = self._selects_during(many, lambda: trend_series(many, user_id="u1"))

        assert a == b, f"{a} selects for 1 excluded lot, {b} for 12"
        # The constant itself, not merely that the two agree: one query per
        # lot in both would satisfy `a == b` and say nothing. 45 holdings
        # once cost 46 statements in list_positions here, and a round trip
        # to sqlite costs nothing -- so every local timing stayed green.
        assert a == QUERIES_PER_SERIES_WITH_EXCLUDED

    def test_a_fully_priced_portfolio_does_not_pay_for_the_lookup(self):
        none = self._series(excluded=0)

        a = self._selects_during(none, lambda: trend_series(none, user_id="u1"))

        assert a == QUERIES_PER_SERIES


class TestWhatTheSizeFiltersOut:
    """Two filters in `unmeasured_size` that no other test exercises.

    An independent review probed both: deleting either one left all seven
    excluded-value and statement-count tests green, because every fixture
    above has exactly one baseline row dated at the window start and every
    trade dated inside the window. Both filters were therefore load-bearing
    and unguarded at once.
    """

    def test_a_buy_before_the_window_is_not_added(self):
        session = _engine()
        _one_unpriced_lot(
            session,
            trades=[
                # Dated 2025. The position was carried in, and the baseline
                # row below already prices what it carried -- adding the
                # purchase that built it counts the same money twice.
                ("GONE", TradeAction.buy, 500.0, 20.0, "2025-06-02"),
                ("GONE", TradeAction.buy, 100.0, 30.0, D2),
            ],
        )
        _baseline(session, "GONE", shares=1000.0, price=10.0)

        out = trend_series(session, user_id="u1")

        # 10000 carried in + 3000 bought inside the window. The 2025 buy is
        # worth 10000 on its own, so dropping the date filter does not shift
        # the figure slightly -- it nearly doubles it.
        assert out.excluded_value == pytest.approx(13000.0)

    def test_a_baseline_from_another_year_is_not_used(self):
        session = _engine()
        _one_unpriced_lot(
            session, trades=[("GONE", TradeAction.buy, 100.0, 30.0, D2)]
        )
        _baseline(session, "GONE", shares=1000.0, price=10.0)
        # annual_baselines is unique on (lot_id, as_of_date), so another
        # year's row sits beside this one rather than replacing it. Dated
        # AFTER the window, because that is both the realistic case -- next
        # year's baselines get seeded while this year's series is still
        # being read -- and the only one this test can see.
        #
        # A PRIOR year cannot be detected here, and finding out why is the
        # point. The lookup ASSIGNS per lot rather than accumulating, so
        # extra rows overwrite instead of summing, and the unique index
        # hands them back in date order -- the window's own row lands last
        # and wins anyway. Two reviews predicted "the carried-in value
        # doubles"; both were wrong about the mechanism, and a fixture
        # built on that prediction was green with the filter deleted.
        _baseline(
            session, "GONE", shares=800.0, price=5.0, as_of="2027-01-01"
        )

        out = trend_series(session, user_id="u1")

        # 10000 carried in + 3000 bought. The 2027 row would carry in 4000.
        assert out.excluded_value == pytest.approx(13000.0)
