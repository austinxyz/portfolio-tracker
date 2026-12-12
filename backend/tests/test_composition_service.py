"""Composition over time: what the money is spread across, day by day.

The one thing this page treats differently from the trend page is a
MISSING PRICE. The trend page drops the whole day; this page carries the
last known price forward -- but only BETWEEN a lot's first and last quote
in the window, never past the last one.

That boundary is why `priced_span` exists as its own function rather than
as a look-ahead inside the day loop. A look-ahead has to answer "is there
another quote after today", and the natural way to write it -- "only carry
while more quotes remain" -- silently drops the last quoted day itself.
Deriving the span first makes that mistake structurally impossible.
"""

import datetime as dt

import pytest

from app.services.composition import (
    UNCLASSIFIED,
    carried_prices,
    composition_series,
    group_daily,
    priced_span,
)


def d(day: int) -> dt.date:
    """Trading days are irrelevant here; consecutive dates are enough."""
    return dt.date(2026, 3, 1) + dt.timedelta(days=day)


class TestPricedSpan:
    def test_spans_from_the_first_quote_to_the_last(self):
        span = priced_span([d(5), d(2), d(9)])

        assert span == (d(2), d(9))

    def test_a_single_quote_spans_that_one_day(self):
        # Not None, and not an empty range: one quote is a span of one day,
        # and the lot counts on that day.
        assert priced_span([d(4)]) == (d(4), d(4))

    def test_a_lot_that_was_never_quoted_has_no_span(self):
        # The state that drives the "N holdings were never priced" figure.
        # It has to be distinguishable from a span, not a degenerate one.
        assert priced_span([]) is None


class TestCarriedPrices:
    """The three-part rule, one test per part.

    The third is the one that matters: an implementation that carries the
    last price forever passes the first two and fails only this one.
    """

    # Quoted on days 2 and 6 only, out of a window running 0..8.
    WINDOW = [d(i) for i in range(9)]

    def test_a_lot_is_absent_before_its_first_quote(self):
        carried = carried_prices({d(2): 10.0, d(6): 12.0}, self.WINDOW)

        assert d(0) not in carried
        assert d(1) not in carried
        assert carried[d(2)] == 10.0

    def test_a_gap_between_quotes_holds_the_previous_price(self):
        carried = carried_prices({d(2): 10.0, d(6): 12.0}, self.WINDOW)

        # Days 3, 4, 5 have no quote of their own and sit inside the span.
        assert carried[d(3)] == 10.0
        assert carried[d(4)] == 10.0
        assert carried[d(5)] == 10.0
        # And the day that does have one uses its own, not the carried one.
        assert carried[d(6)] == 12.0

    def test_a_lot_is_absent_again_after_its_last_quote(self):
        carried = carried_prices({d(2): 10.0, d(6): 12.0}, self.WINDOW)

        assert d(7) not in carried
        assert d(8) not in carried

    def test_a_lot_never_quoted_contributes_nothing(self):
        assert carried_prices({}, self.WINDOW) == {}


class TestGrouping:
    """Layers are per-day totals of the lots that fall in each group.

    The grouping key is handed in, so the same machinery serves both tabs.
    That is the point of the first test: whichever way the lots are cut,
    the day's total is the same money.
    """

    # Three lots, two days. Values are per-lot market value already.
    PER_LOT = {
        "AAA@1": {d(0): 100.0, d(1): 110.0},
        "BBB@2": {d(0): 200.0, d(1): 190.0},
        "CCC@3": {d(0): 50.0, d(1): 50.0},
    }

    def test_the_day_totals_the_same_money_whichever_way_it_is_cut(self):
        # Buckets put AAA and BBB together; accounts put AAA and CCC
        # together. Deliberately different partitions -- a fixture where
        # both cuts produce the same groups could not tell them apart.
        by_bucket = group_daily(self.PER_LOT, {"AAA@1": "broad", "BBB@2": "broad", "CCC@3": "china"})
        by_account = group_daily(self.PER_LOT, {"AAA@1": "RH", "BBB@2": "Chase", "CCC@3": "RH"})

        assert sorted(by_bucket[d(0)]) == ["broad", "china"]
        assert sorted(by_account[d(0)]) == ["Chase", "RH"]
        for day in (d(0), d(1)):
            assert sum(by_bucket[day].values()) == sum(by_account[day].values())

    def test_lots_in_the_same_group_are_added_together(self):
        by_bucket = group_daily(self.PER_LOT, {"AAA@1": "broad", "BBB@2": "broad", "CCC@3": "china"})

        assert by_bucket[d(0)]["broad"] == 300.0
        assert by_bucket[d(1)]["broad"] == 300.0

    def test_a_lot_absent_on_a_day_does_not_contribute_that_day(self):
        # BBB drops out on day 1 -- outside its span, per carried_prices.
        per_lot = {"AAA@1": {d(0): 100.0, d(1): 110.0}, "BBB@2": {d(0): 200.0}}

        grouped = group_daily(per_lot, {"AAA@1": "broad", "BBB@2": "china"})

        assert grouped[d(0)] == {"broad": 100.0, "china": 200.0}
        # Not `{"broad": 110.0, "china": 0.0}` -- a zero layer is a claim
        # that the group is worth nothing, which is not what absent means.
        assert grouped[d(1)] == {"broad": 110.0}

    def test_a_lot_with_no_bucket_lands_in_its_own_group(self):
        # The denominator here is EVERY priced holding, so unclassified is
        # a layer rather than an exclusion. A 100% stack missing a slice is
        # not 100%. (The buckets page's ring uses a seven-bucket
        # denominator instead, and that is fine on a ring.)
        grouped = group_daily(
            {"AAA@1": {d(0): 100.0}, "ZZZ@9": {d(0): 25.0}},
            {"AAA@1": "broad", "ZZZ@9": UNCLASSIFIED},
        )

        assert grouped[d(0)] == {"broad": 100.0, UNCLASSIFIED: 25.0}


# --------------------------------------------------------------------------
# From here on the database is real. The pure functions above are fed
# hand-made values; what goes wrong down here is the joins -- which lots,
# which prices, which bucket, and on which days.
# --------------------------------------------------------------------------


def _engine():
    from sqlalchemy.pool import StaticPool
    from sqlmodel import Session, SQLModel, create_engine

    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    SQLModel.metadata.create_all(engine)
    return Session(engine)


def _seed(session, *, accounts, prices, buckets=()):
    """accounts: {name: {ticker: shares}}. prices: {ticker: {isoday: price}}."""
    from app.models import Account, Lot, TaxType, TickerBucket
    from app.services.prices import upsert_prices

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
    for ticker, bucket in buckets:
        session.add(TickerBucket(ticker=ticker, bucket=bucket))
    session.commit()

    upsert_prices(
        session,
        [
            (ticker, dt.date.fromisoformat(day), value)
            for ticker, by_day in prices.items()
            for day, value in by_day.items()
        ],
    )


class TestSeriesFromTheDatabase:
    def test_cuts_the_same_money_two_ways(self):
        session = _engine()
        _seed(
            session,
            accounts={"RH": {"AAA": 10.0}, "Chase": {"BBB": 5.0}},
            prices={
                "AAA": {"2026-01-02": 10.0, "2026-01-05": 12.0},
                "BBB": {"2026-01-02": 20.0, "2026-01-05": 20.0},
            },
            buckets=[("AAA", "broad"), ("BBB", "broad")],
        )

        by_bucket = composition_series(session, user_id="u1", dimension="bucket")
        by_account = composition_series(session, user_id="u1", dimension="account")

        # Both tabs cut the same money: one bucket, two accounts.
        assert [p.day for p in by_bucket.points] == [p.day for p in by_account.points]
        for a, b in zip(by_bucket.points, by_account.points):
            assert sum(a.groups.values()) == pytest.approx(sum(b.groups.values()))
        assert sorted(by_bucket.groups) == ["broad"]
        assert sorted(by_account.groups) == ["Chase", "RH"]

    def test_a_ticker_with_no_bucket_becomes_the_unclassified_layer(self):
        session = _engine()
        _seed(
            session,
            accounts={"RH": {"AAA": 10.0, "ZZZ": 1.0}},
            prices={"AAA": {"2026-01-02": 10.0}, "ZZZ": {"2026-01-02": 25.0}},
            buckets=[("AAA", "broad")],
        )

        out = composition_series(session, user_id="u1", dimension="bucket")

        assert out.points[0].groups == {"broad": pytest.approx(100.0), UNCLASSIFIED: pytest.approx(25.0)}

    def test_counts_the_holdings_it_could_never_price(self):
        # The only observation point: a never-priced holding contributes 0
        # to every layer, so skipping it and counting it as zero draw the
        # same chart. The count is what makes the difference visible.
        session = _engine()
        _seed(
            session,
            accounts={"RH": {"AAA": 10.0, "ILLQD": 3.0}},
            prices={"AAA": {"2026-01-02": 10.0}},
            buckets=[("AAA", "broad")],
        )

        out = composition_series(session, user_id="u1", dimension="bucket")

        assert out.never_priced == 1
        assert out.never_priced_cost == pytest.approx(3.0)


class TestTheWindowStartIsNotDuplicated:
    def test_the_module_defines_no_date_literal_of_its_own(self):
        """Static, because no behavioural test reaches this.

        A second `date(2026, 1, 1)` here would agree with the trend page
        today and diverge the first time anyone changed one of them --
        and every test would stay green through the divergence.
        """
        import ast
        import inspect

        import app.services.composition as module

        tree = ast.parse(inspect.getsource(module))
        literals = [
            node
            for node in ast.walk(tree)
            if isinstance(node, ast.Call)
            and isinstance(node.func, ast.Name)
            and node.func.id == "date"
        ]

        assert literals == [], "window start must come from trend.TREND_SINCE"
        # And it really is imported, so the assertion above is not passing
        # merely because nothing sets a window at all.
        assert module.TREND_SINCE is not None


# --------------------------------------------------------------------------
# WHO is in a day, which is a different question from what they were worth.
#
# `_seed` above builds holdings only. The population question is about lots
# whose share count CHANGED inside the window, and answering it needs a
# ledger, so these seed their own.
# --------------------------------------------------------------------------


def _seed_lot(session, *, account_name, ticker, current_shares, status, sells=()):
    """One lot plus the sells that got it to `current_shares`.

    `sells` is [(isoday, shares)]. Worked this way round because that is how
    the service works it: shares on a past day are derived backwards from
    what is held now, never forwards from an opening balance nothing wrote.
    """
    from app.models import Account, Lot, LotStatus, TaxType, Trade, TradeAction

    account = session.exec(
        __import__("sqlmodel").select(Account).where(Account.name == account_name)
    ).first()
    if account is None:
        account = Account(user_id="u1", name=account_name, tax_type=TaxType.taxable)
        session.add(account)
        session.commit()
        session.refresh(account)

    lot = Lot(
        user_id="u1",
        account_id=account.id,
        ticker=ticker,
        current_shares=current_shares,
        avg_cost=2.0,
        avg_cost_source="markdown",
        status=LotStatus.closed if status == "closed" else LotStatus.active,
    )
    session.add(lot)
    session.commit()
    session.refresh(lot)

    for day, shares in sells:
        session.add(
            Trade(
                lot_id=lot.id,
                action=TradeAction.sell,
                shares=shares,
                price=10.0,
                trade_date=dt.date.fromisoformat(day),
            )
        )
    session.commit()
    return lot


class TestWhoIsInADay:
    """The population is who held shares that day, not who holds them now.

    Reading `status == active` answers the second question. On the stacked
    chart the difference reads as a slightly shorter left edge; on anything
    that divides by the day's total it makes every share wrong, because the
    denominator is short.
    """

    def test_a_lot_cleared_mid_window_counts_on_the_days_before_the_sale(self):
        session = _engine()
        _seed_lot(session, account_name="RH", ticker="KEPT", current_shares=10.0, status="active")
        _seed_lot(
            session,
            account_name="Chase",
            ticker="SOLD",
            current_shares=0.0,
            status="closed",
            sells=[("2026-01-06", 100.0)],
        )
        from app.services.prices import upsert_prices

        upsert_prices(
            session,
            [("KEPT", dt.date(2026, 1, day), 5.0) for day in range(2, 9)]
            + [("SOLD", dt.date(2026, 1, day), 3.0) for day in range(2, 7)],
        )

        out = composition_series(session, user_id="u1", dimension="account")
        by_day = {point.day: point.groups for point in out.points}

        # 100 shares at 3.00 on every day up to and including the one before
        # the sale. Asserting the VALUE, not merely the group's presence:
        # a RED whose message never mentions 300.0 has not pinned how much.
        assert by_day[dt.date(2026, 1, 2)].get("Chase") == pytest.approx(300.0)
        assert by_day[dt.date(2026, 1, 5)].get("Chase") == pytest.approx(300.0)

    def test_the_sale_day_itself_holds_nothing_at_the_close(self):
        session = _engine()
        _seed_lot(session, account_name="RH", ticker="KEPT", current_shares=10.0, status="active")
        _seed_lot(
            session,
            account_name="Chase",
            ticker="SOLD",
            current_shares=0.0,
            status="closed",
            sells=[("2026-01-06", 100.0)],
        )
        from app.services.prices import upsert_prices

        upsert_prices(
            session,
            [("KEPT", dt.date(2026, 1, day), 5.0) for day in range(2, 9)]
            + [("SOLD", dt.date(2026, 1, day), 3.0) for day in range(2, 7)],
        )

        out = composition_series(session, user_id="u1", dimension="account")
        by_day = {point.day: point.groups for point in out.points}

        # Absent, not present-and-zero: a zero layer claims the group is
        # worth nothing, which is not what "sold" means.
        assert "Chase" not in by_day[dt.date(2026, 1, 6)]

    def test_a_lot_cleared_before_the_window_is_not_a_never_priced_holding(self):
        """The figure counts holdings it could not price, not rows it read.

        A lot cleared before the window has no quotes in it -- the refresh
        only fetches tickers on open lots, so its rows are never revisited --
        and it held nothing on any day in it either. Counting it pads a
        sentence whose whole job is disclosure.

        The failure is quiet by construction: never_priced_cost multiplies
        by current_shares, which is zero for such a lot, so the count climbs
        while the cost does not. Both figures look sane on their own.
        """
        session = _engine()
        _seed_lot(session, account_name="RH", ticker="KEPT", current_shares=10.0, status="active")
        _seed_lot(
            session,
            account_name="Chase",
            ticker="GONE",
            current_shares=0.0,
            status="closed",
            sells=[("2025-12-15", 100.0)],
        )
        from app.services.prices import upsert_prices

        upsert_prices(session, [("KEPT", dt.date(2026, 1, day), 5.0) for day in range(2, 9)])

        out = composition_series(session, user_id="u1", dimension="account")

        assert out.never_priced == 0
        assert out.never_priced_cost == pytest.approx(0.0)
        # And it is in no layer either, which is the half that would still
        # hold if the count were merely reported differently.
        assert all("Chase" not in point.groups for point in out.points)

    def test_a_lot_sold_on_the_window_start_itself_is_still_out(self):
        """The case that separates the real predicate from the cheap one.

        "Held any day in the window" and "has a trade dated on or after the
        window start" agree everywhere except here: a lot whose last sale is
        dated exactly the start holds nothing at the close of that day or any
        day after it, yet its trade satisfies the date test. Without this
        case the two predicates are indistinguishable, and the cheap one
        quietly pads never_priced again.
        """
        session = _engine()
        _seed_lot(session, account_name="RH", ticker="KEPT", current_shares=10.0, status="active")
        _seed_lot(
            session,
            account_name="Chase",
            ticker="EDGE",
            current_shares=0.0,
            status="closed",
            sells=[("2026-01-01", 100.0)],
        )
        from app.services.prices import upsert_prices

        upsert_prices(session, [("KEPT", dt.date(2026, 1, day), 5.0) for day in range(2, 9)])

        out = composition_series(session, user_id="u1", dimension="account")

        assert out.never_priced == 0
        assert all("Chase" not in point.groups for point in out.points)

    def test_the_unpriced_cost_of_a_lot_cleared_mid_window_is_what_it_held(self):
        """The figure the count is paired with has to describe the same lot.

        `never_priced_cost` multiplied by `current_shares`, which is zero for
        a lot cleared inside the window -- so the count would say "1 holding
        we could not price" beside a cost of nothing. Each figure reads
        plausibly on its own; together they are false. That is the exact
        shape this page already pays attention to, and widening the lot
        query is what made it reachable: before, `status == active` dropped
        such a lot from both figures.
        """
        session = _engine()
        _seed_lot(session, account_name="RH", ticker="KEPT", current_shares=10.0, status="active")
        _seed_lot(
            session,
            account_name="Chase",
            ticker="DARK",
            current_shares=0.0,
            status="closed",
            sells=[("2026-01-05", 100.0)],
        )
        from app.services.prices import upsert_prices

        upsert_prices(session, [("KEPT", dt.date(2026, 1, day), 5.0) for day in range(2, 9)])

        out = composition_series(session, user_id="u1", dimension="account")

        assert out.never_priced == 1
        # 100 shares at the seeded avg_cost of 2.00 -- what it held, not what
        # it holds.
        assert out.never_priced_cost == pytest.approx(200.0)

    def test_the_unpriced_cost_uses_the_most_the_lot_held_in_the_window(self):
        """Separates "what it holds now" from "what it held", on a lot that
        is still open. Without a lot that BOTH reduced and is still held, the
        two readings agree everywhere the other tests look."""
        session = _engine()
        _seed_lot(session, account_name="RH", ticker="KEPT", current_shares=10.0, status="active")
        _seed_lot(
            session,
            account_name="Chase",
            ticker="DIMMED",
            current_shares=10.0,
            status="active",
            sells=[("2026-01-05", 90.0)],
        )
        from app.services.prices import upsert_prices

        upsert_prices(session, [("KEPT", dt.date(2026, 1, day), 5.0) for day in range(2, 9)])

        out = composition_series(session, user_id="u1", dimension="account")

        assert out.never_priced == 1
        # Held 100 before the sale, 10 after. 100 x 2.00, not 10 x 2.00.
        assert out.never_priced_cost == pytest.approx(200.0)
