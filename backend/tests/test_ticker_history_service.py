"""The single-ticker page: prices, my fills, and a cost line.

The cost line is the part with a definition worth arguing about. It is NOT
acquisition cost: it starts from the lot's YEAR-START state, whose price is
a market mark off a year-end statement rather than anything anyone paid.
That makes it the same basis the overview's annual cards already use, which
is why the machinery here is `annual.py`'s and not a second copy of it.

The first version of this change started the line from
`lots.opening_cost_per_share` and compared its end state to `lots.avg_cost`.
Both were wrong: that column is the year-end MARK (and is the very column
acquisition-cost-import exists to overwrite), and in that basis there is no
stored average to compare against. Measured on the real ledger, only 5 of
25 active lots could draw a line at all and roughly one or two would show
an actual step.
"""

import datetime as dt
import uuid

import pytest

from app.models import Trade, TradeAction

AS_OF = dt.date(2026, 1, 1)


def _trade(day: str, action: TradeAction, shares: float, price: float) -> Trade:
    return Trade(
        lot_id=uuid.uuid4(),
        action=action,
        shares=shares,
        price=price,
        fees=0.0,
        trade_date=dt.date.fromisoformat(day),
    )


def _buy(day: str, shares: float, price: float) -> Trade:
    return _trade(day, TradeAction.buy, shares, price)


def _sell(day: str, shares: float, price: float) -> Trade:
    return _trade(day, TradeAction.sell, shares, price)


class TestTheCostLineIsTheAnnualBasis:
    def test_a_purchase_this_year_lifts_the_basis(self):
        from app.services.ticker_history import cost_line

        line = cost_line(
            as_of=AS_OF,
            baseline_shares=100.0,
            baseline_cost=10.0,
            current_shares=200.0,
            trades=[_buy("2026-03-02", 100.0, 20.0)],
        )

        assert line.unavailable is None
        # Flat at the year-start mark until the buy, blended after it.
        assert line.level_on(dt.date(2026, 2, 1)) == pytest.approx(10.0)
        assert line.level_on(dt.date(2026, 4, 1)) == pytest.approx(15.0)

    def test_the_line_starts_at_the_year_start_mark_not_the_acquisition_cost(self):
        """The whole point of the basis change, and the only case that shows it.

        NVDA in production: `avg_cost` is $33.87 -- a genuine long-held low
        basis -- while the year-start mark is $188.62. A line starting from
        the acquisition cost would sit five times lower and would not be the
        figure the annual cards are computed from.

        The fixture deliberately makes the two DIFFER. On the twelve lots
        seeded from the Jan-1 rows they happen to be equal (models.py:295
        records that coincidence), so a fixture copied from production shape
        cannot tell the two starting points apart.
        """
        from app.services.ticker_history import cost_line

        line = cost_line(
            as_of=AS_OF,
            baseline_shares=220.3975,
            baseline_cost=188.62,          # the year-start mark, NOT the $33.87
            current_shares=220.3975,       # that `lots.avg_cost` holds

            trades=[],
        )

        assert line.unavailable is None
        assert line.level_on(dt.date(2026, 6, 1)) == pytest.approx(188.62)

    def test_trades_before_the_baseline_date_are_not_replayed(self):
        """The baseline already contains them.

        `annual.py` slices the ledger at `trade_date >= as_of` for exactly
        this reason, and the aggregate that forgot to shipped a position
        whose 2025 buy was counted twice.
        """
        from app.services.ticker_history import cost_line

        line = cost_line(
            as_of=AS_OF,
            baseline_shares=100.0,
            baseline_cost=10.0,
            current_shares=100.0,
            trades=[_buy("2025-06-02", 50.0, 4.0)],   # before the baseline
        )

        assert line.unavailable is None
        assert line.level_on(dt.date(2026, 6, 1)) == pytest.approx(10.0)

    def test_a_position_opened_this_year_starts_at_its_first_buy(self):
        """No baseline, and none needed: it held nothing at year start.

        For these lots the line IS acquisition cost. One line, two meanings
        depending on the lot -- which is why the page has to label it.
        """
        from app.services.ticker_history import cost_line

        line = cost_line(
            as_of=AS_OF,
            baseline_shares=None,
            baseline_cost=None,
            current_shares=30.0,
            trades=[_buy("2026-05-18", 30.0, 154.67)],
        )

        assert line.unavailable is None
        assert line.level_on(dt.date(2026, 6, 1)) == pytest.approx(154.67)


class TestWhenTheLineCannotBeDrawn:
    def test_shares_at_year_start_with_no_baseline_is_refused(self):
        """`VTI | RH` in production: 70.305 shares, zero recorded trades.

        The ledger has no record of how the position was built. `annual.py`
        refuses the same condition, and its reason is the one that matters:
        treating it as zero counts the position's entire year of
        appreciation as this year's gain.
        """
        from app.services.ticker_history import cost_line

        line = cost_line(
            as_of=AS_OF,
            baseline_shares=None,
            baseline_cost=None,
            current_shares=70.305,
            trades=[],
        )

        assert line.unavailable == "no_baseline"
        assert line.steps == ()

    def test_a_ledger_that_does_not_reach_the_current_share_count_is_refused(self):
        from app.services.ticker_history import cost_line

        line = cost_line(
            as_of=AS_OF,
            baseline_shares=100.0,
            baseline_cost=10.0,
            current_shares=100.6,                     # 0.6 unaccounted for
            trades=[_buy("2026-03-02", 0.0001, 20.0)],
        )

        assert line.unavailable == "ledger_gap"
        assert line.steps == ()

    def test_the_two_refusals_are_distinguishable(self):
        """Same shape on screen, opposite actions.

        One says "the ledger never recorded how you got this"; the other
        says "the ledger is there but does not add up". Collapsing them into
        one reason sends the reader after the wrong thing.
        """
        from app.services.ticker_history import cost_line

        missing = cost_line(
            as_of=AS_OF, baseline_shares=None, baseline_cost=None,
            current_shares=70.305, trades=[],
        )
        gap = cost_line(
            as_of=AS_OF, baseline_shares=100.0, baseline_cost=10.0,
            current_shares=100.6, trades=[],
        )

        assert missing.unavailable != gap.unavailable

    def test_selling_everything_this_year_is_not_a_gap(self):
        """Shares reaching zero is a real end state, not a broken ledger."""
        from app.services.ticker_history import cost_line

        line = cost_line(
            as_of=AS_OF,
            baseline_shares=50.0,
            baseline_cost=10.0,
            current_shares=0.0,
            trades=[_sell("2026-04-02", 50.0, 12.0)],
        )

        assert line.unavailable is None


class TestWhereAFillSits:
    """The x axis is trading-day INDEX, and five real fills are not on it.

    2026-02-28 and 2026-05-31 are a Saturday and a Sunday, and QQQ and VOO
    were both bought on each; NVDA was bought on Sunday 2026-01-04. Those
    dates carry no price row and no index.

    Dropping them is the shape `trend-page` was blocked for -- a trade on a
    day the loop never visits simply disappears. Snapping them to a
    neighbouring trading day misstates the date instead, and with no tooltip
    on this page nothing can contradict it.
    """

    DAYS = [
        dt.date(2026, 2, 26),   # Thu
        dt.date(2026, 2, 27),   # Fri
        dt.date(2026, 3, 2),    # Mon
        dt.date(2026, 3, 3),    # Tue
    ]

    def test_a_trading_day_lands_on_its_own_index(self):
        from app.services.ticker_history import fill_position

        assert fill_position(dt.date(2026, 3, 2), self.DAYS) == pytest.approx(2.0)

    def test_a_saturday_fill_lands_between_the_days_around_it(self):
        from app.services.ticker_history import fill_position

        at = fill_position(dt.date(2026, 2, 28), self.DAYS)

        # Strictly between Friday (1) and Monday (2) -- equal to either
        # would be a snap, and this is the real 2026-02-28 QQQ buy.
        assert 1.0 < at < 2.0

    def test_a_fill_before_the_first_day_is_not_dropped(self):
        from app.services.ticker_history import fill_position

        assert fill_position(dt.date(2026, 1, 4), self.DAYS) is not None

    def test_an_empty_calendar_yields_no_position(self):
        from app.services.ticker_history import fill_position

        assert fill_position(dt.date(2026, 3, 2), []) is None


def _engine():
    from sqlalchemy.pool import StaticPool
    from sqlmodel import Session, SQLModel, create_engine

    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    SQLModel.metadata.create_all(engine)
    return Session(engine)


def _seed(session, *, ticker, holdings, prices, trades=(), baselines=(), opening=None):
    """holdings: {account: shares}. prices: {isoday: price}."""
    opening = opening or {}
    from app.models import Account, AnnualBaseline, Lot, TaxType
    from app.services.prices import upsert_prices

    lots = {}
    for name, shares in holdings.items():
        account = Account(user_id="u1", name=name, tax_type=TaxType.taxable)
        session.add(account)
        session.commit()
        session.refresh(account)
        lot = Lot(
            user_id="u1",
            account_id=account.id,
            ticker=ticker,
            current_shares=shares,
            avg_cost=10.0,
            avg_cost_source="markdown",
        )
        if name in opening:
            lot.opening_shares, lot.opening_cost_per_share = opening[name]
        session.add(lot)
        session.commit()
        session.refresh(lot)
        lots[name] = lot

    for account_name, day, action, shares, price in trades:
        session.add(
            Trade(
                lot_id=lots[account_name].id,
                action=action,
                shares=shares,
                price=price,
                fees=0.0,
                trade_date=dt.date.fromisoformat(day),
            )
        )
    for account_name, shares, unit in baselines:
        session.add(
            AnnualBaseline(
                user_id="u1",
                lot_id=lots[account_name].id,
                as_of_date=AS_OF,
                shares=shares,
                price_per_share=unit,
                source="jan1_statement",
            )
        )
    session.commit()

    rows = [(ticker, dt.date.fromisoformat(d), p) for d, p in prices.items()]
    if rows:
        upsert_prices(session, rows)
    return lots


class TestTheSeriesFromTheDatabase:
    def test_a_holding_with_no_fills_still_draws_a_flat_line(self):
        """Three of production's tickers are exactly this: an opening
        balance and not one recorded trade. "I have not traded this" is a
        real answer, and it is NOT the same as having no prices."""
        from app.services.ticker_history import ticker_history

        session = _engine()
        _seed(
            session,
            ticker="ARKX",
            holdings={"Chase": 50.0},
            prices={"2026-03-02": 30.0, "2026-03-03": 31.0},
            baselines=[("Chase", 50.0, 30.02)],
        )

        out = ticker_history(session, user_id="u1", ticker="ARKX")

        assert out.fills == ()
        assert out.no_prices is False
        assert out.lots[0].unavailable is None
        assert out.lots[0].annual_basis == pytest.approx(30.02)

    def test_a_holding_with_no_prices_is_a_different_state(self):
        from app.services.ticker_history import ticker_history

        session = _engine()
        _seed(session, ticker="ILLQD", holdings={"Chase": 10.0}, prices={},
              baselines=[("Chase", 10.0, 50.0)])

        out = ticker_history(session, user_id="u1", ticker="ILLQD")

        assert out.no_prices is True
        assert out.points == ()

    def test_prices_before_the_window_are_not_drawn(self):
        from app.services.ticker_history import ticker_history

        session = _engine()
        _seed(
            session,
            ticker="AAA",
            holdings={"Chase": 100.0},
            prices={"2025-12-30": 9.0, "2026-03-02": 10.0, "2026-03-03": 11.0},
            baselines=[("Chase", 100.0, 9.5)],
        )

        out = ticker_history(session, user_id="u1", ticker="AAA")

        assert [p.day for p in out.points] == [
            dt.date(2026, 3, 2),
            dt.date(2026, 3, 3),
        ]

    def test_a_weekday_with_no_price_breaks_the_line(self):
        """06-08 is a Monday and carries no price, so 06-09 breaks."""
        from app.services.ticker_history import ticker_history

        session = _engine()
        _seed(
            session,
            ticker="AAA",
            holdings={"Chase": 100.0},
            prices={
                "2026-06-04": 10.0,   # Thu
                "2026-06-05": 11.0,   # Fri   -- Monday 06-08 deliberately absent
                "2026-06-09": 12.0,   # Tue
                "2026-06-10": 13.0,   # Wed
            },
            baselines=[("Chase", 100.0, 9.5)],
        )

        out = ticker_history(session, user_id="u1", ticker="AAA")

        assert [p.break_before for p in out.points] == [False, False, True, False]

    def test_a_weekend_alone_is_not_a_break(self):
        """The other half, and the one that matters.

        Friday to Monday is three calendar days with nothing missing. An
        implementation that broke on any date gap would mark it, putting a
        break in the line every single week -- and a test that only checked
        the case above would never notice.
        """
        from app.services.ticker_history import ticker_history

        session = _engine()
        _seed(
            session,
            ticker="AAA",
            holdings={"Chase": 100.0},
            prices={
                "2026-06-04": 10.0,   # Thu
                "2026-06-05": 11.0,   # Fri
                "2026-06-08": 12.0,   # Mon -- present this time
                "2026-06-09": 13.0,   # Tue
            },
            baselines=[("Chase", 100.0, 9.5)],
        )

        out = ticker_history(session, user_id="u1", ticker="AAA")

        assert [p.break_before for p in out.points] == [False, False, False, False]

    def test_statement_count_does_not_grow_with_the_number_of_fills(self):
        from sqlalchemy import event

        from app.services.ticker_history import ticker_history

        def selects_during(session, fn):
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

        def built(n):
            session = _engine()
            _seed(
                session,
                ticker="AAA",
                holdings={"Chase": 100.0 + n},
                prices={f"2026-03-{d:02d}": 10.0 for d in range(2, 8)},
                trades=[("Chase", "2026-03-03", TradeAction.buy, 1.0, 10.0)] * n,
                baselines=[("Chase", 100.0, 9.5)],
            )
            return session

        few, many = built(1), built(20)

        a = selects_during(few, lambda: ticker_history(few, user_id="u1", ticker="AAA"))
        b = selects_during(many, lambda: ticker_history(many, user_id="u1", ticker="AAA"))

        assert a == b, f"{a} selects for 1 fill, {b} for 20"


    def test_the_line_reads_annual_baselines_not_the_lots_opening_columns(self):
        """Which SOURCE, pinned on a value rather than on an absence.

        Both columns are populated here and they DISAGREE: the lot carries
        $120 in `opening_cost_per_share` while the baseline row says $9.50.

        That disagreement has to be manufactured. On the twelve production
        lots seeded from the Jan-1 rows the two are EQUAL -- models.py
        records that coincidence explicitly -- so a fixture copied from
        production shape cannot tell the two sources apart, and neither can
        a fixture that simply leaves `opening_*` empty: that one reddens
        because the column is missing, not because the wrong one was read.

        `annual_baselines` is the right source because
        `acquisition-cost-import` exists to overwrite `opening_*`, and that
        table exists to survive it.
        """
        from app.services.ticker_history import ticker_history

        session = _engine()
        _seed(
            session,
            ticker="AAA",
            holdings={"Chase": 100.0},
            prices={"2026-03-02": 10.0, "2026-03-03": 11.0},
            baselines=[("Chase", 100.0, 9.50)],
            opening={"Chase": (100.0, 120.00)},
        )

        out = ticker_history(session, user_id="u1", ticker="AAA")

        assert out.lots[0].annual_basis == pytest.approx(9.50)


class TestStepsArePositioned:
    def test_a_step_dated_off_the_calendar_gets_a_fractional_index(self):
        """A Saturday buy makes a step on a date the price series has no row
        for. Production has five such fills.

        Positioned here rather than in the client: the client's only handle
        is the date, and a lookup that misses has nowhere sensible to fall
        back to -- defaulting to index 0 put the step at the chart's left
        edge and drew the cost line backwards through everything.
        """
        from app.services.ticker_history import ticker_history

        session = _engine()
        _seed(
            session,
            ticker="AAA",
            holdings={"Chase": 200.0},
            prices={
                "2026-02-26": 10.0,   # Thu
                "2026-02-27": 11.0,   # Fri
                "2026-03-02": 12.0,   # Mon
            },
            trades=[("Chase", "2026-02-28", TradeAction.buy, 100.0, 11.5)],  # Sat
            baselines=[("Chase", 100.0, 9.5)],
        )

        out = ticker_history(session, user_id="u1", ticker="AAA")
        steps = out.lots[0].steps

        assert steps[-1].day == dt.date(2026, 2, 28)
        # Strictly between Friday (1) and Monday (2), and emphatically not 0.
        assert 1.0 < steps[-1].at < 2.0


class TestAnnotationsResolve:
    def test_no_class_annotation_names_a_class_defined_later(self):
        """A forward reference in a dataclass annotation.

        On Python 3.12 -- what this project targets and what production runs
        -- annotations are evaluated when the class is defined, so a name
        defined later in the module raises NameError on import. Python 3.14
        defers the evaluation and imports it happily. Smart App Control
        forces this suite onto a signed 3.14, i.e. onto the one version that
        CANNOT see the defect.

        `typing.get_type_hints` cannot stand in for this: by the time any
        test runs the module is fully loaded and the later name resolves.
        The first version of this guard did exactly that, stayed green with
        the defect reinstated, and was caught only by probing it.

        So this asserts the SOURCE-level property instead -- every class
        named in an annotation is defined above the class using it -- which
        holds on any interpreter.
        """
        import ast
        import pathlib

        source = pathlib.Path("app/services/ticker_history.py").read_text("utf-8")
        tree = ast.parse(source)
        classes = {n.name for n in tree.body if isinstance(n, ast.ClassDef)}

        defined: set[str] = set()
        for node in tree.body:
            if not isinstance(node, ast.ClassDef):
                continue
            for stmt in node.body:
                if not isinstance(stmt, ast.AnnAssign) or stmt.annotation is None:
                    continue
                for ref in ast.walk(stmt.annotation):
                    if isinstance(ref, ast.Name) and ref.id in classes:
                        assert ref.id in defined, (
                            f"{node.name} annotates with {ref.id}, which is "
                            f"defined later in the module -- NameError on 3.12"
                        )
            defined.add(node.name)
