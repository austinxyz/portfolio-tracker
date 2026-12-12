"""Time-weighted return of the portfolio, against a benchmark.

Cash sits OUTSIDE the portfolio boundary. Every buy is an inflow and every
sell an outflow, which is what lets a return be computed at all without a
cash account and without any record of deposits: whether a purchase was
funded from savings or from selling something else is a distinction only a
money-weighted figure cares about, and this is not one.

    r_t = (V_t - F_t) / V_{t-1} - 1        F_t = net buying, fees excluded
    cumulative = product(1 + r_t) - 1

Values, not prices and shares. Passing per-ticker market values makes the
basket fall out of the data structure rather than being a rule someone has
to remember: a ticker with no price on a day has no key on that day, so
"priced on both ends of this segment" is precisely the intersection of the
two days' keys.
"""

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from typing import Optional, cast

from sqlmodel import Session, col, select

from app.models import (
    Account,
    AnnualBaseline,
    Lot,
    Price,
    TickerBucket,
    Trade,
    TradeAction,
)
from app.services.annual import shares_held_at

#: The benchmarks. Read out of `prices` like any other ticker -- a close is
#: the same fact whether or not it is held, and a second table for it would
#: let one (ticker, date) carry two disagreeing values with nothing on
#: screen saying which the chart used.
#:
#: They carry prices ONLY because they happen to be held: the fetch list is
#: `select(Lot.ticker).where(status == active)`. Introducing a benchmark
#: that is NOT held means changing that list AND `resolve_day_pair`, which
#: takes the two latest `as_of_date` across the whole table and feeds the
#: overview's and the positions page's notion of "today".
BENCHMARKS = ("SPY", "QQQ")

#: How far back the series looks.
#:
#: The price query is bounded by this rather than fetching a ticker's whole
#: history: the result set would otherwise grow with every year of stored
#: prices, and on sqlite and localhost that growth costs nothing, so it
#: would only ever show up against a hosted database.
#:
#: Year-start, mirroring `ANNUAL_AS_OF` in routers/portfolio.py, which
#: carries the same "one year for now" reasoning. Today this changes
#: nothing -- production prices begin 2026-01-02, so the bound and the
#: whole history are the same span, which is exactly why the test that
#: pins it seeds a PRIOR-YEAR price. Two rules that agree on the current
#: data cannot be told apart by a fixture drawn from it.
TREND_SINCE = date(2026, 1, 1)


@dataclass(frozen=True)
class Slice:
    """Which holdings the series covers.

    ONE query key carrying a prefixed value (`all`, `acct:<name>`,
    `bucket:<slug>`) rather than two keys. Two keys make "both set at
    once" a representable state, which needs a precedence rule, and a
    precedence rule is a thing readers get wrong. One key rules it out.

    The key is deliberately not `account`, `acct` or `bucket`: those
    already mean something on other pages, and this console has shipped a
    bug where one key served two purposes -- both sides unit-tested, both
    green, visible only by clicking in a real browser.
    """

    kind: str
    value: Optional[str]


ALL = Slice(kind="all", value=None)

_PREFIXES = {"acct": "account", "bucket": "bucket"}


def parse_slice(raw: Optional[str]) -> Slice:
    """Read the `slice` parameter, falling back to everything.

    Never raises. The URL is external input, and a renamed account should
    leave an old bookmark showing the whole portfolio rather than an error
    page.
    """
    if not raw or raw == "all":
        return ALL

    prefix, _, value = raw.partition(":")
    kind = _PREFIXES.get(prefix)
    if kind is None or not value:
        return ALL
    return Slice(kind=kind, value=value)


def shares_at_close(
    day: date, *, current_shares: float, trades: Iterable[Trade]
) -> float:
    """Shares held at the END of `day`.

    `shares_held_at` answers for the OPEN -- it sums trades dated on or
    after `as_of` and subtracts them from what is held now, so the day's
    own fills are still ahead of it. V_t is a closing value, so the day's
    fills belong in it.

    Built on that function rather than beside it: "how many shares on day
    d" already had two disagreeing implementations in this codebase at
    once, and the surviving one carries the comment explaining why. The
    equivalent statement -- the open of the next trading day -- is what the
    tests reconcile against, and needing to know which day is "next" is
    exactly why the implementation does not use it.
    """
    trades = list(trades)
    same_day = sum(
        trade.shares if trade.action is TradeAction.buy else -trade.shares
        for trade in trades
        if trade.trade_date == day
    )
    return shares_held_at(day, current_shares=current_shares, trades=trades) + same_day


def segment_return(
    *,
    prev: Mapping[str, float],
    curr: Mapping[str, float],
    flow: Mapping[str, float],
) -> Optional[float]:
    """One segment's return, or None when it is not defined.

    `prev` and `curr` are per-ticker market values on the two days; `flow`
    is per-ticker net buying on the later day, fees excluded.
    """
    basket = prev.keys() & curr.keys()
    if not basket:
        return None

    opening = sum(prev[ticker] for ticker in basket)
    if opening == 0:
        return None

    closing = sum(curr[ticker] for ticker in basket)
    flows = sum(flow.get(ticker, 0.0) for ticker in basket)
    return (closing - flows) / opening - 1


@dataclass(frozen=True)
class Chained:
    """A chained run of segments.

    `cumulative` is the compounded return over the segments that were
    defined. `skipped` counts the ones that were not -- days where the
    basket was empty on one end or the other. Those days are NOT carried
    as zero: a flat segment asserts "nothing moved", and an undefined one
    supports no such claim.
    """

    cumulative: float
    #: One entry per input day, cumulative return to date -- `None` on a day
    #: whose segment could not be measured. Aligned with the input by
    #: construction rather than by a rule the caller has to remember:
    #: compacting the defined entries and indexing them by day ordinal
    #: shifts every later day by one, and truncating to the shortest run
    #: hides the length mismatch without correcting the shift.
    points: tuple[Optional[float], ...]
    #: The move across the segment ENDING on each day, aligned with
    #: `points`. `None` where there was no measurable segment: the origin
    #: has nothing behind it, and a day whose basket is empty measures
    #: nothing.
    #:
    #: Handed out rather than recomputed by the caller. Chaining already
    #: derives these -- a second implementation of the same predicate is
    #: how `shares_held_at` came to have two versions that were both green
    #: and disagreed.
    segments: tuple[Optional[float], ...]
    skipped: int
    #: Index of the day the curve is anchored at, or None when no day can
    #: carry one. NOT day zero: a window can open on a day with nothing
    #: priced, and anchoring there would credit the next day's whole value
    #: as a gain.
    first_index: Optional[int]


def _percent(value: Optional[float]) -> Optional[float]:
    """Scale a ratio to percent, carrying `None` through untouched."""
    return None if value is None else value * 100


def chain(days: Sequence[tuple[Mapping[str, float], Mapping[str, float]]]) -> Chained:
    """Compound consecutive segments of (values, flows) into one return.

    The first day contributes the 0% origin rather than a segment; a return
    needs two ends.
    """
    growth = 1.0
    points: list[Optional[float]] = []
    segments: list[Optional[float]] = []
    skipped = 0
    first: Optional[int] = None

    for index, (values, flows) in enumerate(days):
        if not values:
            # Nothing priced: this day can neither anchor the curve nor
            # close a segment.
            if first is not None:
                skipped += 1
            points.append(None)
            segments.append(None)
            continue

        if first is None:
            first = index
            points.append(0.0)
            segments.append(None)
            continue

        r = segment_return(prev=days[index - 1][0], curr=values, flow=flows)
        if r is None:
            skipped += 1
            points.append(None)
            segments.append(None)
            continue

        growth *= 1 + r
        points.append(growth - 1)
        segments.append(r)

    return Chained(
        cumulative=growth - 1,
        points=tuple(points),
        segments=tuple(segments),
        skipped=skipped,
        first_index=first,
    )


@dataclass(frozen=True)
class TrendPoint:
    day: date
    #: Cumulative portfolio return to this day, in percent.
    portfolio: float
    #: Cumulative return per benchmark to this day, in percent.
    #:
    #: A mapping rather than two named fields so that rendering iterates
    #: over whatever is here. Named fields let a caller draw the first one
    #: and forget the second, and nothing about that reads as wrong.
    benchmarks: Mapping[str, float]
    #: That day's priced market value, following the slice.
    #:
    #: NOT the same population as `portfolio`: the return divides by the
    #: comparable basket (tickers priced on both ends of the segment), and a
    #: holding missing a quote on either end is outside that return while
    #: still being that day's money. The two agree on almost every day,
    #: which is why `outside_segment` exists to say when they do not.
    value: float
    #: The move since the previous DRAWN point, in percent, or `None` when
    #: there was no measurable segment -- the first point, or the first one
    #: after a break.
    #:
    #: `None`, never `0.0`. A flat segment asserts the portfolio did not
    #: move; an unmeasurable one supports no such claim.
    #:
    #: Note that the CUMULATIVE return does compound across a break --
    #: chaining runs over the drawn days and does not know a day was
    #: dropped between two of them. The segment is withheld there because
    #: it would be labelled as one point's move while spanning several
    #: days, including ones nobody could price.
    segment: Optional[float]
    #: How many holdings were priced on this day but sat outside the
    #: segment's comparable basket -- `None` when there is no segment.
    #:
    #: `None` rather than `0`: with no basket there is nothing to have been
    #: excluded from, and "excluded nobody" would be a false statement
    #: rather than an empty one. Same distinction as `segment` itself, and
    #: both predicates therefore test for `None`, not for a value.
    outside_segment: Optional[int]
    #: True when comparable days were dropped immediately before this one,
    #: so the line should not be drawn into it.
    #:
    #: Stated rather than implied. Trading days are not contiguous calendar
    #: days, so the client cannot tell a dropped day from a weekend by
    #: looking at the dates -- and a gap in the array, which is what the
    #: design originally proposed, is exactly as invisible.
    break_before: bool


@dataclass(frozen=True)
class TrendOut:
    start: Optional[date]
    end: Optional[date]
    points: tuple[TrendPoint, ...]
    portfolio_return: float
    #: Cumulative return per benchmark, and the portfolio's lead over each,
    #: in percentage points. Keyed identically; every key here is drawable.
    benchmark_returns: Mapping[str, float]
    excess_pp: Mapping[str, float]
    #: The benchmarks that carried at least one price in the window.
    benchmarks: tuple[str, ...]
    #: The ones that carried none, LISTED rather than flagged: the page has
    #: to name them, and a per-benchmark bool would let a key sit there
    #: with nobody reading it.
    unavailable_benchmarks: tuple[str, ...]
    skipped_days: int
    #: Days a basket existed but a benchmark could not be priced, per
    #: benchmark. A SEPARATE measure from `skipped_days`, and they are not
    #: meant to agree: that one also counts days lost to an empty basket,
    #: and a day missing both benchmarks is charged once to each here.
    #: Anyone adding these up expecting the total is reading two questions
    #: as one. Keyed only by available benchmarks -- an absent one is
    #: already reported as unavailable, and charging it days as well sends
    #: the reader to backfill three dates when the whole series is gone.
    missing_benchmark_days: Mapping[str, int]
    #: Holdings that never carried a price over the drawn days, and their
    #: cost. THE ONLY observable difference between excluding them and
    #: counting them as zero -- both draw an identical curve, so without a
    #: count no test and no reader can tell the two apart.
    excluded_positions: int
    excluded_value: float


def _lot_key(lot: Lot) -> str:
    """Identity within a basket.

    Per LOT, not per ticker: the same ticker is held in two accounts on
    production, and collapsing them would let one account's missing price
    silently drop the other account's shares out of the basket too.
    """
    return f"{lot.ticker}@{lot.id}"


def trend_series(
    session: Session,
    *,
    user_id: str,
    since: Optional[date] = None,
    slice: Slice = ALL,
) -> TrendOut:
    """The whole series, derived on read.

    Nothing is stored. Backfilling a price that was missing has to make the
    affected day correct on the next request, and a materialised series
    would answer with a stale number while saying nothing about being stale.

    THREE QUERIES for a fully priced portfolio, FOUR when any holding was
    never priced across the drawn days -- the fourth fetches those lots'
    year-start baselines, and it runs only when there are such lots. Either
    way the count is fixed: it does not grow with the window length or the
    lot count. Fetching prices a day at a time costs nothing on sqlite and
    nothing on localhost, so every local timing stays green and the cost
    shows up only against a hosted database -- this repository has already
    shipped that once. The guard is a statement COUNT, not a stopwatch, and
    there are two of them: `QUERIES_PER_SERIES` pins the first case,
    `QUERIES_PER_SERIES_WITH_EXCLUDED` the second.
    """
    since = since or TREND_SINCE

    # The slice narrows the lots, and it does so INSIDE this statement --
    # resolving an account name or a bucket's tickers with its own query
    # first would make the statement count depend on which slice was
    # asked for.
    #
    # A well-formed slice that matches nothing yields no lots and so an
    # empty series. That is deliberate and is not the same as
    # `parse_slice`'s fallback: malformed input falls back to everything
    # because a stale bookmark should not error, but a nameable account
    # that does not exist must not be answered with somebody else's
    # number under its name.
    # EVERY lot, not just the open ones. A period's return covers what was
    # held DURING it: a position closed inside the window has market value
    # on the days it was held and flows on the day it went, and filtering
    # by status erases both from every historical day -- so marking a lot
    # closed rewrote the curve retroactively.
    #
    # It reported Roth IRA at +39.42% where the answer is +4.78%. The
    # only holding that survived to today was a 3x leveraged ETF, and its
    # daily moves were compounded as if they were the whole account, while
    # a position carried in at the start of the year and cleared at a loss
    # of about a third simply was not there. Survivorship bias, and which
    # way it leans depends on
    # what was sold -- so it is invisible on data where nothing was.
    #
    # `annual` and `composition` already take every lot. This was the only
    # one of the three that did not, and nothing said why.
    #
    # NOT a parameter. The other value of a switch produces a biased
    # number, and there is one caller.
    where = [Lot.user_id == user_id]
    if slice.kind == "account":
        where.append(
            col(Lot.account_id).in_(
                select(Account.id).where(
                    Account.user_id == user_id, Account.name == slice.value
                )
            )
        )
    elif slice.kind == "bucket":
        # By TICKER, because that is how a bucket is stored -- one row per
        # ticker, no account. The same ticker held in two accounts belongs
        # to the bucket twice, and both lots have to come along.
        where.append(
            col(Lot.ticker).in_(
                select(TickerBucket.ticker).where(TickerBucket.bucket == slice.value)
            )
        )

    lots = list(session.exec(select(Lot).where(*where)).all())

    trades_by_lot: dict[object, list[Trade]] = {}
    if lots:
        for trade in session.exec(
            select(Trade).where(col(Trade.lot_id).in_([lot.id for lot in lots]))
        ).all():
            trades_by_lot.setdefault(trade.lot_id, []).append(trade)

    wanted = {lot.ticker for lot in lots} | set(BENCHMARKS)
    by_day: dict[date, dict[str, float]] = {}
    for row in session.exec(
        select(Price).where(col(Price.ticker).in_(wanted), Price.as_of_date >= since)
    ).all():
        by_day.setdefault(row.as_of_date, {})[row.ticker] = row.price

    days = sorted(by_day)

    # Benchmarks that can be compared against at all. THIS FILTER RUNS
    # BEFORE the intersection below, and the order is load-bearing rather
    # than stylistic: a benchmark with no prices whatsoever shares no day
    # with anything, so intersecting first would empty `drawn` outright --
    # and because the portfolio is chained over that same day set, the
    # symptom is not a missing comparison line but a blank chart.
    #
    # "At least one day" is the test, not "every day". Requiring every day
    # is the same as having no filter, since one gap would drop the whole
    # benchmark.
    available = tuple(b for b in BENCHMARKS if any(b in by_day[d] for d in days))
    unavailable = tuple(b for b in BENCHMARKS if b not in available)

    # Which days the page can actually compare. A day some available
    # benchmark cannot price is not one of them, whatever the portfolio
    # did: one day set drives every line, or the headline compares periods
    # that differ per benchmark with no room on screen to say so.
    #
    # The "priced at t-1 AND t" half is NOT implemented here. It follows
    # from adjacency: a day that fails this test never becomes the endpoint
    # of any segment. Do not pull the two apart.
    drawn = [
        day
        for day in days
        if all(b in by_day[day] for b in available)
        and any(lot.ticker in by_day[day] for lot in lots)
    ]

    def values_on(day: date) -> dict[str, float]:
        prices_today = by_day[day]
        out: dict[str, float] = {}
        for lot in lots:
            price = prices_today.get(lot.ticker)
            if price is None:
                continue
            out[_lot_key(lot)] = (
                shares_at_close(
                    day,
                    current_shares=lot.current_shares,
                    trades=trades_by_lot.get(lot.id, []),
                )
                * price
            )
        return out

    def flows_between(after: date, upto: date) -> dict[str, float]:
        """Money crossing the boundary in (after, upto].

        Bucketed by INTERVAL, not by calendar day, and that distinction is
        the whole point. A trade can fall on a date that carries no price
        row at all -- nobody ran a fetch, the market was shut for it, the
        ticker was briefly unpriced -- and such a date is not in `days` to
        be iterated over. Attributing flows day-by-day silently loses those
        trades, and the segment spanning the gap then sees extra shares
        with no inflow to explain them: a deposit, drawn as a gain.

        Fees are absent on purpose: they leave cash, which is outside this
        boundary.
        """
        out: dict[str, float] = {}
        for lot in lots:
            net = sum(
                (t.shares if t.action is TradeAction.buy else -t.shares) * t.price
                for t in trades_by_lot.get(lot.id, [])
                if after < t.trade_date <= upto
            )
            if net:
                out[_lot_key(lot)] = net
        return out

    usable: list[tuple[Mapping[str, float], Mapping[str, float]]] = []
    for index, day in enumerate(drawn):
        flows = {} if index == 0 else flows_between(drawn[index - 1], day)
        usable.append((values_on(day), flows))

    skipped = len(days) - len(drawn)

    # Counted over days that HAD a basket, so a day nobody could price is
    # not blamed on a benchmark whose price was sitting there all along.
    basket_days = [d for d in days if any(lot.ticker in by_day[d] for lot in lots)]
    missing_benchmark_days = {
        b: sum(1 for d in basket_days if b not in by_day[d]) for b in available
    }

    portfolio = chain(usable)
    chained = {
        b: chain([({b: by_day[day][b]}, {}) for day in drawn]) for b in available
    }
    # A day whose segment could not be measured has no cumulative return,
    # and the vertical axis IS the cumulative return -- there is no height
    # at which to draw it. So it does not become a point; it becomes a gap,
    # and the next day that IS drawn is marked as following a break.
    #
    # Do NOT go back to compacting the defined entries and indexing them by
    # day ordinal: that attaches a later day's return to an earlier day's
    # date, and the truncation that used to follow hid the length mismatch
    # without correcting the shift.
    plotted = [
        index
        for index in range(len(drawn))
        if portfolio.points[index] is not None
        and all(chained[b].points[index] is not None for b in available)
    ]
    dropped = (set(days) - set(drawn)) | {
        drawn[index] for index in range(len(drawn)) if index not in set(plotted)
    }
    def _breaks_before(position: int, index: int) -> bool:
        return position > 0 and any(
            drawn[plotted[position - 1]] < d < drawn[index] for d in dropped
        )

    points = tuple(
        TrendPoint(
            day=drawn[index],
            portfolio=cast(float, portfolio.points[index]) * 100,
            value=sum(usable[index][0].values()),
            segment=(
                None
                if position == 0 or _breaks_before(position, index)
                else _percent(portfolio.segments[index])
            ),
            outside_segment=(
                None
                if position == 0 or _breaks_before(position, index)
                # The basket is the intersection, so "priced today and not
                # in it" is exactly what today has that yesterday lacked.
                else len(
                    usable[index][0].keys() - usable[plotted[position - 1]][0].keys()
                )
            ),
            benchmarks={
                b: cast(float, chained[b].points[index]) * 100 for b in available
            },
            break_before=_breaks_before(position, index),
        )
        for position, index in enumerate(plotted)
    )

    # Priced at least once across the days actually drawn. A holding that
    # never was is not in any basket and contributes nothing anywhere.
    ever_priced = {key for value, _ in usable for key in value}
    excluded = [lot for lot in lots if _lot_key(lot) not in ever_priced]

    # How big the unmeasured part was, which is the whole reason the count
    # above is reported at all. NOT `current_shares * avg_cost`: that asks
    # "what do these cost me today", which is zero on both factors for a
    # closed lot -- so the page said "N positions, $0.00" about positions
    # that really did hold money inside the window.
    #
    # Window-start baseline value, zero when there is no baseline row, PLUS
    # in-window buys. ONE expression and no branch, and that matters twice
    # over: a lot opened inside the window falls out as "0 + what went in",
    # and a lot that was carried in AND added to is not understated. An
    # earlier draft read "baseline if there is one, else the buys", which
    # silently dropped the in-window buys of a carried-in lot -- about a
    # quarter of that position's basis.
    #
    # Not the sale proceeds either. Those are undefined for a position
    # still open and still unpriced, which is the case this field was built
    # for, so that basis needs a fallback and stops being one rule.
    #
    # ONE query for the baselines, not one per lot. `list_positions` once
    # cost 46 statements for 45 holdings here, and it never showed up
    # locally -- a round trip to sqlite costs nothing. The guard is
    # QUERIES_PER_SERIES_WITH_EXCLUDED, asserted as an exact number --
    # NOT `QUERIES_PER_SERIES`, which pins the fully priced path where this
    # block never runs. Both guards exist because the two existing ones
    # price every holding, so they passed unchanged when this was added.
    baseline_value: dict[object, float] = {}
    if excluded:
        for row in session.exec(
            select(AnnualBaseline).where(
                col(AnnualBaseline.lot_id).in_([lot.id for lot in excluded]),
                AnnualBaseline.as_of_date == since,
            )
        ).all():
            # Assignment, not accumulation, and `annual_baselines` is
            # unique on (lot_id, as_of_date) -- so with the date pinned
            # above, at most one row per lot can arrive and there is
            # nothing to accumulate. Drop that date filter and this stops
            # summing extra years but starts picking whichever row came
            # back last, which is why the test for it has to use a
            # baseline dated AFTER the window: an earlier one loses to the
            # window's own row in index order and the bug hides.
            baseline_value[row.lot_id] = float(row.shares) * float(
                row.price_per_share
            )

    def unmeasured_size(lot: Lot) -> float:
        carried_in = baseline_value.get(lot.id, 0.0)
        bought = sum(
            trade.shares * trade.price
            for trade in trades_by_lot.get(lot.id, [])
            if trade.action is TradeAction.buy and trade.trade_date >= since
        )
        return carried_in + bought

    portfolio_return = portfolio.cumulative * 100
    benchmark_returns = {b: chained[b].cumulative * 100 for b in available}
    return TrendOut(
        start=drawn[0] if drawn else None,
        end=drawn[-1] if drawn else None,
        points=points,
        portfolio_return=portfolio_return,
        benchmark_returns=benchmark_returns,
        excess_pp={b: portfolio_return - r for b, r in benchmark_returns.items()},
        benchmarks=available,
        unavailable_benchmarks=unavailable,
        skipped_days=skipped,
        missing_benchmark_days=missing_benchmark_days,
        excluded_positions=len(excluded),
        excluded_value=sum(unmeasured_size(lot) for lot in excluded),
    )
