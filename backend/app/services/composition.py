"""What the money is spread across, day by day.

Reuses the trend page's machinery for "how many shares on day d" and for
the window start, but treats a MISSING PRICE the opposite way: the trend
page drops the whole day, this page carries the last known price forward.

That is not laziness about unifying them. A carried price invents a zero
return, and a return is the entire content of the trend page. Composition
only cares about proportion, and a carried price gives the same proportion
as the day before -- which is a fact, not a fabrication.
"""

from dataclasses import dataclass
from datetime import date
from typing import Iterable, Mapping, Optional, Sequence

from sqlmodel import Session, col, select

from app.models import Account, Lot, LotStatus, Price, TickerBucket, Trade
from app.services.trend import TREND_SINCE, shares_at_close


def priced_span(days_with_price: Iterable[date]) -> Optional[tuple[date, date]]:
    """The first and last day this lot was quoted, or None if never.

    Derived up front rather than looked ahead to from inside the day loop.
    A look-ahead has to answer "is there another quote after today", and
    the natural spelling -- carry only while more quotes remain -- silently
    drops the last quoted day itself. Deriving the span makes that mistake
    unavailable.
    """
    days = sorted(days_with_price)
    return (days[0], days[-1]) if days else None


def carried_prices(
    quotes: Mapping[date, float], days: Sequence[date]
) -> dict[date, float]:
    """The price to use for one lot on each day, or absent.

    Absent outside the lot's span in BOTH directions. Carrying past the
    last quote would keep a lot that stopped being priced three months ago
    contributing a zombie value to every later denominator -- and every
    other layer's share would be wrong by that much, silently.
    """
    span = priced_span(quotes)
    if span is None:
        return {}
    first, last = span

    out: dict[date, float] = {}
    held: Optional[float] = None
    for day in days:
        if day < first or day > last:
            continue
        held = quotes.get(day, held)
        # Executable rather than a comment: `day >= first` and `first` is
        # quoted, so the carry always has something to carry.
        assert held is not None
        out[day] = held
    return out


#: The group a holding falls into when no bucket has been assigned to its
#: ticker. A layer of its own rather than an exclusion: the denominator on
#: this page is every priced holding, and a 100% stack missing a slice is
#: not 100%. The buckets page's ring uses a seven-bucket denominator and
#: leaves unclassified without an arc -- legitimate there, because a ring
#: can state its denominator beside itself.
UNCLASSIFIED = "unclassified"


def group_daily(
    per_lot: Mapping[str, Mapping[date, float]],
    group_of: Mapping[str, str],
) -> dict[date, dict[str, float]]:
    """Per-day totals for each group.

    A lot absent on a day contributes nothing AND creates no zero entry:
    a zero layer asserts the group is worth nothing, which is a different
    claim from "we cannot price it".
    """
    out: dict[date, dict[str, float]] = {}
    for lot_key, by_day in per_lot.items():
        group = group_of[lot_key]
        for day, value in by_day.items():
            day_groups = out.setdefault(day, {})
            day_groups[group] = day_groups.get(group, 0.0) + value
    return out


@dataclass(frozen=True)
class CompositionPoint:
    day: date
    #: Absolute market value per group. A group absent on a day is absent
    #: from this mapping, not present with 0.0.
    groups: dict[str, float]


@dataclass(frozen=True)
class CompositionOut:
    points: tuple[CompositionPoint, ...]
    #: Every group that appears anywhere in the window, ordered by the LAST
    #: day's value descending. Fixed for the whole window: a stack whose
    #: layers reorder day by day cannot be read.
    groups: tuple[str, ...]
    #: Holdings with no price anywhere in the window. They contribute 0 to
    #: every layer, so skipping them and counting them as zero draw the
    #: same chart -- this count is the only place the difference shows.
    never_priced: int
    never_priced_cost: float


def composition_series(
    session: Session,
    *,
    user_id: str,
    dimension: str,
    since: Optional[date] = None,
) -> CompositionOut:
    """Per-day market value grouped by bucket or by account.

    The window start comes from the trend page rather than a constant of
    its own: "from which day" is one question, and two constants would
    diverge the first time anyone changed one.
    """
    since = since or TREND_SINCE

    # Every lot, not just the open ones. Which of them belongs in a given
    # day is decided per-day below, from the ledger -- `status` answers
    # "held now", and this page is asking "held then".
    lots = list(session.exec(select(Lot).where(Lot.user_id == user_id)).all())
    if not lots:
        return CompositionOut(points=(), groups=(), never_priced=0, never_priced_cost=0.0)

    accounts = {
        account.id: account.name
        for account in session.exec(
            select(Account).where(col(Account.id).in_({lot.account_id for lot in lots}))
        ).all()
    }
    buckets = {
        row.ticker: row.bucket
        for row in session.exec(
            select(TickerBucket).where(col(TickerBucket.ticker).in_({lot.ticker for lot in lots}))
        ).all()
    }
    trades_by_lot: dict[str, list[Trade]] = {}
    for trade in session.exec(
        select(Trade).where(col(Trade.lot_id).in_([lot.id for lot in lots]))
    ).all():
        trades_by_lot.setdefault(trade.lot_id, []).append(trade)

    quotes: dict[str, dict[date, float]] = {}
    for row in session.exec(
        select(Price).where(
            col(Price.ticker).in_({lot.ticker for lot in lots}), Price.as_of_date >= since
        )
    ).all():
        quotes.setdefault(row.ticker, {})[row.as_of_date] = row.price

    days = sorted({day for by_day in quotes.values() for day in by_day})

    per_lot: dict[str, dict[date, float]] = {}
    group_of: dict[str, str] = {}
    never_priced = 0
    never_priced_cost = 0.0

    for lot in lots:
        key = f"{lot.ticker}@{lot.id}"
        held = {
            day: shares_at_close(
                day, current_shares=lot.current_shares, trades=trades_by_lot.get(lot.id, [])
            )
            for day in days
        }
        # Gates BOTH the layers and the never-priced figure, deliberately in
        # one place. A lot cleared before the window holds nothing on any day
        # in it, and it has no quotes either -- the refresh only fetches
        # tickers on open lots, so a cleared position's rows are never
        # revisited. Counting it as "never priced" would pad a disclosure
        # with holdings that were never held during the window at all.
        if max(held.values(), default=0.0) <= 0:
            continue
        carried = carried_prices(quotes.get(lot.ticker, {}), days)
        if not carried:
            never_priced += 1
            # The most it held in the window, NOT what it holds now. The two
            # agree for a lot that never traded, and disagree for exactly the
            # lots this query started returning: one cleared inside the
            # window holds nothing now, so `current_shares` would report a
            # cost of zero beside a count of one. Each figure reads
            # plausibly alone; together they are false, which is the failure
            # this sentence exists to prevent rather than commit.
            never_priced_cost += (lot.avg_cost or 0.0) * max(held.values(), default=0.0)
            continue
        # `if held[day] > 0`, so a day the lot did not hold is ABSENT rather
        # than present at zero. A zero layer claims the group is worth
        # nothing; absent says it is not in the group that day, and only the
        # second is true. This bites on both edges -- the days after a lot is
        # cleared and the days before one is opened -- and the second edge
        # was reachable before this change too, whenever the ticker was
        # quoted earlier in the window than the lot was bought.
        per_lot[key] = {
            day: held[day] * price for day, price in carried.items() if held[day] > 0
        }
        group_of[key] = (
            accounts.get(lot.account_id, "")
            if dimension == "account"
            else buckets.get(lot.ticker, UNCLASSIFIED)
        )

    grouped = group_daily(per_lot, group_of)
    points = tuple(CompositionPoint(day=day, groups=grouped[day]) for day in sorted(grouped))

    # Order by the LAST day's value, so layer order and the ring's colour
    # ranking come from the same number rather than two that can disagree.
    last = points[-1].groups if points else {}
    everywhere = {group for point in points for group in point.groups}
    groups = tuple(sorted(everywhere, key=lambda g: (-last.get(g, 0.0), g)))

    return CompositionOut(
        points=points,
        groups=groups,
        never_priced=never_priced,
        never_priced_cost=never_priced_cost,
    )
