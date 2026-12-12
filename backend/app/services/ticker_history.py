"""One ticker: its closing prices, my fills, and a cost line.

THE COST LINE IS NOT ACQUISITION COST. It starts from the lot's year-start
state, whose price is a market mark taken off a year-end statement --
`annual_baselines.price_per_share`, which `models.py` labels "a MARKET mark,
not a cost". That makes this line the same basis the overview's annual cards
are computed from, so the machinery below is `annual.py`'s rather than a
second copy of it: `shares_held_at` for "how many shares on that day", the
`trade_date >= as_of` slice so the baseline's own history is not replayed on
top of it, and the same refusal when a lot held shares at year start with no
baseline to start from.

Two bases therefore coexist on this page, and on production they differ by
five times (NVDA: $33.87 acquired against a $188.62 year-start mark). Both
are shown, each labelled. This repository has already paid $17,100 for one
number wearing the other's name.
"""

from dataclasses import dataclass
from datetime import date, timedelta
from typing import Iterable, Optional, Sequence

from sqlmodel import col, select

from app.models import Account, AnnualBaseline, Lot, Price, Trade, TradeAction
from app.services.annual import shares_held_at
from app.services.trend import TREND_SINCE

#: Float residue, not a business tolerance. Matches `annual.py`,
#: `cost_basis.py` and `trades.py`, which all use this value. Real ledger
#: disagreements are five orders of magnitude larger -- ARKG is off by
#: 0.6074 shares -- so no test can tell this value from 1e-6, and none
#: should claim to.
_EPS = 1e-9

#: Why a cost line could not be drawn. Two reasons, deliberately distinct:
#: they look identical on screen and call for opposite actions.
NO_BASELINE = "no_baseline"
LEDGER_GAP = "ledger_gap"


@dataclass(frozen=True)
class CostLine:
    """A step per change in the year-to-date basis, or a reason there is none.

    RAW steps: `(day, value)`. Positioning them on the chart's axis needs
    the price calendar, which this function does not have -- the assembly
    layer turns these into `CostStep`s with a fractional index.
    """

    steps: tuple[tuple[date, float], ...]
    unavailable: Optional[str] = None

    def level_on(self, day: date) -> Optional[float]:
        """The basis in force on `day`, or None before the line begins."""
        level = None
        for when, value in self.steps:
            if when <= day:
                level = value
            else:
                break
        return level


def cost_line(
    *,
    as_of: date,
    baseline_shares: Optional[float],
    baseline_cost: Optional[float],
    current_shares: float,
    trades: Iterable[Trade],
) -> CostLine:
    """The year-to-date basis, stepped.

    `baseline_*` is the lot's `annual_baselines` row, or None when it has
    none. Passing `lots.opening_cost_per_share` here would be a mistake: it
    holds the same kind of value today only by coincidence, and it is the
    column acquisition-cost-import exists to overwrite.
    """
    trades = list(trades)
    # The baseline IS the position on `as_of`; everything that built it is
    # already priced in. Replaying those trades as well counts them twice.
    ledger: Sequence[Trade] = sorted(
        (t for t in trades if t.trade_date >= as_of), key=lambda t: t.trade_date
    )

    if baseline_shares is None:
        held = shares_held_at(as_of, current_shares=current_shares, trades=trades)
        if held > _EPS:
            # The ledger never recorded how this position was built.
            # Starting from zero does not fail -- it silently reports the
            # position's whole history as this year's buying.
            return CostLine(steps=(), unavailable=NO_BASELINE)
        shares, cost = 0.0, 0.0
        steps: list[tuple[date, float]] = []
    else:
        shares, cost = float(baseline_shares), float(baseline_cost or 0.0)
        steps = [(as_of, cost)]

    for trade in ledger:
        if trade.action is TradeAction.buy:
            total = shares * cost + trade.shares * trade.price
            shares += trade.shares
            cost = total / shares if shares > _EPS else 0.0
            steps.append((trade.trade_date, cost))
        else:
            # A sale removes shares without moving the average.
            shares -= trade.shares

    if abs(shares - float(current_shares)) > _EPS:
        return CostLine(steps=(), unavailable=LEDGER_GAP)

    return CostLine(steps=tuple(steps))


def fill_position(day: date, days: Sequence[date]) -> Optional[float]:
    """Where a fill sits on the trading-day axis, fractionally if need be.

    The axis is spaced by trading-day index, and five of the 134 real fills
    are dated on a weekend -- days that carry no price row and therefore no
    index. Neither obvious shortcut is acceptable:

      dropping them loses a real purchase, which is the failure
      `trend-page` was blocked for;

      snapping them to the nearest trading day moves the date, and this
      page has no tooltip that could say otherwise.

    So a date between two trading days gets a fractional index, interpolated
    on calendar days. The marker then sits visibly off the price line, which
    is correct: it was not filled at any price on that line.
    """
    if not days:
        return None
    if day in days:
        return float(days.index(day))

    before = [i for i, d in enumerate(days) if d < day]
    after = [i for i, d in enumerate(days) if d > day]
    if not before:
        return 0.0
    if not after:
        return float(len(days) - 1)

    lo, hi = before[-1], after[0]
    span = (days[hi] - days[lo]).days
    return lo + (hi - lo) * ((day - days[lo]).days / span)


@dataclass(frozen=True)
class Fill:
    """One recorded trade, positioned on the trading-day axis."""

    day: date
    account: str
    action: str
    shares: float
    price: float
    #: Fractional trading-day index. Not an integer for the five real fills
    #: dated on a weekend -- see `fill_position`.
    at: float


@dataclass(frozen=True)
class CostStep:
    """One change in the year-to-date basis, already positioned.

    `at` is a fractional trading-day index, computed the same way a fill's
    is. The client must NOT look the date up itself: a step dated on a
    non-trading day -- a Saturday buy, of which production has five -- is
    not in the price series at all, and a lookup that defaults a miss to
    zero sends the step to the left edge, drawing the cost line backwards
    across the whole chart.
    """

    day: date
    at: float
    value: float


@dataclass(frozen=True)
class LotBasis:
    """What one (ticker, account) can say about its own cost.

    TWO figures, never one. `acquisition` is what the positions page shows;
    `annual_basis` is where the cost line ends up. On production NVDA they
    are $33.87 and $188.62 -- a factor of five -- and this repository has
    already shipped one number wearing the other's name at a cost of
    $17,100. Both travel together so the page cannot show one and imply the
    other.
    """

    account: str
    acquisition: Optional[float]
    annual_basis: Optional[float]
    steps: tuple[CostStep, ...]
    unavailable: Optional[str]


@dataclass(frozen=True)
class TickerPoint:
    day: date
    price: float
    #: Comparable days were dropped immediately before this one. Stated by
    #: the server: trading days are not contiguous calendar days, so a
    #: three-day step is a weekend as often as it is a missing price.
    break_before: bool


@dataclass(frozen=True)
class TickerHistoryOut:
    ticker: str
    points: tuple[TickerPoint, ...]
    fills: tuple[Fill, ...]
    lots: tuple[LotBasis, ...]
    #: No stored price at all in the window -- a different state from "no
    #: fills", and one calling for the opposite action.
    no_prices: bool


def ticker_history(
    session, *, user_id: str, ticker: str, since: date = TREND_SINCE
) -> TickerHistoryOut:
    """Everything the single-ticker page draws.

    Four queries, none of them per-lot or per-day: lots, their trades, the
    price series, and the year-start baselines. Counted rather than timed --
    a round trip costs nothing on sqlite and on localhost, which is exactly
    how a 46-query positions list once shipped from here.
    """
    lots = list(
        session.exec(
            select(Lot).where(Lot.user_id == user_id, Lot.ticker == ticker)
        ).all()
    )

    trades_by_lot: dict[object, list[Trade]] = {}
    baselines: dict[object, AnnualBaseline] = {}
    if lots:
        lot_ids = [lot.id for lot in lots]
        for trade in session.exec(
            select(Trade).where(col(Trade.lot_id).in_(lot_ids))
        ).all():
            trades_by_lot.setdefault(trade.lot_id, []).append(trade)
        for row in session.exec(
            select(AnnualBaseline).where(
                col(AnnualBaseline.lot_id).in_(lot_ids),
                AnnualBaseline.as_of_date == since,
            )
        ).all():
            baselines[row.lot_id] = row

    priced = sorted(
        (row.as_of_date, row.price)
        for row in session.exec(
            select(Price).where(Price.ticker == ticker, Price.as_of_date >= since)
        ).all()
    )
    days = [day for day, _ in priced]

    points = tuple(
        TickerPoint(
            day=day,
            price=price,
            # A break is a day inside the window that carries no price for
            # this ticker. Weekends leave no row either, so the gap alone
            # cannot say -- only a WEEKDAY with no price counts.
            break_before=index > 0
            and _weekdays_between(days[index - 1], day) > 0,
        )
        for index, (day, price) in enumerate(priced)
    )

    accounts = {
        lot.id: session.get(Account, lot.account_id).name for lot in lots
    }

    fills: list[Fill] = []
    for lot in lots:
        for trade in trades_by_lot.get(lot.id, []):
            at = fill_position(trade.trade_date, days)
            if at is None:
                continue
            fills.append(
                Fill(
                    day=trade.trade_date,
                    account=accounts[lot.id],
                    action=trade.action.value,
                    shares=trade.shares,
                    price=trade.price,
                    at=at,
                )
            )
    fills.sort(key=lambda f: (f.day, f.account))

    bases: list[LotBasis] = []
    for lot in lots:
        baseline = baselines.get(lot.id)
        line = cost_line(
            as_of=since,
            baseline_shares=(float(baseline.shares) if baseline else None),
            baseline_cost=(float(baseline.price_per_share) if baseline else None),
            current_shares=float(lot.current_shares or 0.0),
            trades=trades_by_lot.get(lot.id, []),
        )
        bases.append(
            LotBasis(
                account=accounts[lot.id],
                acquisition=(None if lot.avg_cost is None else float(lot.avg_cost)),
                annual_basis=(line.steps[-1][1] if line.steps else None),
                # Nothing to position against without a calendar, and the
                # page draws no chart in that case anyway. `or 0.0` here
                # would be the same silent fallback to the left edge that
                # this indirection exists to remove.
                steps=tuple(
                    CostStep(day=day, at=at, value=value)
                    for day, value in line.steps
                    for at in [fill_position(day, days)]
                    if at is not None
                ),
                unavailable=line.unavailable,
            )
        )
    bases.sort(key=lambda b: b.account)

    return TickerHistoryOut(
        ticker=ticker,
        points=points,
        fills=tuple(fills),
        lots=tuple(bases),
        no_prices=not priced,
    )


def _weekdays_between(earlier: date, later: date) -> int:
    """Weekdays strictly between two days.

    Zero across a weekend, non-zero when a weekday carries no price. The
    client cannot make this distinction from the dates alone, which is why
    the server states it.
    """
    missing = 0
    cursor = earlier + timedelta(days=1)
    while cursor < later:
        if cursor.weekday() < 5:
            missing += 1
        cursor += timedelta(days=1)
    return missing
