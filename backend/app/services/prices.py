import math
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Optional

from sqlalchemy import func
from sqlmodel import Session, col, select

from app.market_calendar import market_today
from app.market_data import fetch_closes, fetch_prices
from app.models import Lot, LotStatus, Price

PriceRow = tuple[str, date, float]


# How far back a call reaches when the caller does not say. Missing a day is
# not a permanent hole: the next call re-fetches the whole window, so gaps
# inside it close by themselves. Only days older than this, with no call in
# between, are lost for good.
DEFAULT_WINDOW_DAYS = 30

# Where a stored price came from. Kept beside the value for the same reason
# cost_basis_source is: a number whose origin is unknown makes every later
# reconciliation guess.
SOURCE_HISTORY = "history"   # a close read off a date-indexed bar
SOURCE_MANUAL = "manual"     # a value handed in by a caller


@dataclass
class RefreshOut:
    fetched: list[str]
    failed: list[str]
    # Trading days actually written. Not derivable from the window: weekends,
    # holidays and a pre-open call all produce fewer days than it spans, and
    # the caller needs to see which it got.
    trading_days: int = 0


def refresh_prices(
    session: Session,
    start: Optional[date] = None,
    end: Optional[date] = None,
) -> RefreshOut:
    """Store every daily close in `[start, end]` for each actively-held ticker.

    THE DATE COMES FROM THE BAR. This used to take one live quote and file it
    under the run date, which is how the table ended up holding three dates
    three days apart with no way to tell a close from a mid-session price.

    One code path serves both uses: a first deep backfill is this function
    with a distant `start`, and the routine top-up is the same call with the
    default window. Writing a separate backfill routine would leave two
    implementations of one rule, and this repository has watched the copies
    disagree.

    Re-fetching the whole window each time is deliberate -- that is what
    closes a gap left by a day nobody ran.

    Not scoped by user_id: a closing price is public data, so the caller's
    token authenticates them but does not narrow which tickers get refreshed.
    Scoping per user would mean whoever refreshes first decides what everyone
    else can see.

    A ticker that comes back with nothing is reported as failed rather than
    raising; the rows that did arrive are stored either way.
    """
    end = end or market_today()
    start = start or end - timedelta(days=DEFAULT_WINDOW_DAYS)
    tickers = sorted(
        session.exec(
            select(Lot.ticker).where(Lot.status == LotStatus.active).distinct()
        ).all()
    )
    if not tickers:
        return RefreshOut(fetched=[], failed=[], trading_days=0)

    rows = fetch_closes(tickers, start, end)
    if rows:
        upsert_prices(
            session,
            [(ticker, day, price) for ticker, day, price in rows],
            source=SOURCE_HISTORY,
        )
    got = {ticker for ticker, _, _ in rows}
    return RefreshOut(
        fetched=sorted(got),
        failed=sorted(t for t in tickers if t not in got),
        trading_days=len({day for _, day, _ in rows}),
    )


def resolve_day_pair(session: Session) -> Optional[tuple[date, date]]:
    """The two trading days a day-over-day change compares, or None.

    ONE IMPLEMENTATION, used by positions, accounts and the portfolio summary
    alike. Two copies would disagree the moment a new trading day lands
    between two requests, and this repository has twice shipped one rule
    twice and watched the copies answer differently.

    "The previous trading day" is THE PREVIOUS ROW. 16a made every stored
    date a real trading day -- there is no row for a weekend or a holiday --
    so this needs no market calendar and must not grow one. A calendar
    subtraction would answer Sunday for a Monday.

    BOTH DATES MAY BE OLDER THAN TODAY, and that is a normal state, not a
    fault. Nothing refreshes prices automatically, so a Monday morning
    commonly compares Friday's close against Thursday's. The existing
    requirement "stale prices are used as-is with a timestamp" already
    refused a server-side freshness threshold; this must not smuggle one in.
    Callers surface the dates instead.

    None when fewer than two trading days exist. Returning (D, D) instead
    would make every day change exactly zero with nothing to notice.
    """
    days = session.exec(
        select(Price.as_of_date)
        .distinct()
        .order_by(col(Price.as_of_date).desc())
        .limit(2)
    ).all()
    if len(days) < 2:
        return None
    return days[0], days[1]


def get_prices_on(
    session: Session, tickers: list[str], on: date
) -> dict[str, float]:
    """Every stored price for `tickers` on exactly `on`, in one round trip.

    Batched for the same reason get_latest_prices is: the per-lot version of
    that lookup cost one statement per position listed, which is free
    against sqlite in a test and against docker on localhost, and a real cost
    only against a hosted database -- the one place nobody profiles.

    A ticker with no row that day is simply absent. Callers must treat a
    missing key as "no comparable price", never as zero.
    """
    if not tickers:
        return {}
    rows = session.exec(
        select(Price.ticker, Price.price).where(
            col(Price.ticker).in_(tickers), Price.as_of_date == on
        )
    ).all()
    return {ticker: float(price) for ticker, price in rows}


def get_latest_price(session: Session, ticker: str) -> Optional[Price]:
    """The most recent stored price for `ticker`, however old it is.

    Returns the whole row rather than a bare float because callers need
    as_of_date too -- staleness is surfaced to them, not filtered here.
    None means no quote at all; it never means zero, and it never triggers
    a fetch.
    """
    return session.exec(
        select(Price)
        .where(Price.ticker == ticker)
        .order_by(Price.as_of_date.desc())
    ).first()


def record_prices(session: Session, rows: list[tuple[str, str, float]]) -> int:
    """Store externally-supplied prices after validating and parsing them.

    Validation happens for the whole batch before anything is written, so a
    single bad row rejects the request instead of leaving half of it stored.

    Rejects non-positive prices: a zero would flow straight into market value
    as if the position were worthless, indistinguishable from a real crash.
    Rejects non-finite ones too -- `math.nan <= 0` is False, so NaN would slip
    past a naive check and then propagate silently through every sum it
    touches, leaving a NaN total with no row to blame.

    Dates arrive as strings and are parsed here rather than by a Pydantic
    `date` field, which would reject before the handler runs and produce a
    422 instead of the 400 this capability promises.
    """
    parsed: list[PriceRow] = []
    for ticker, raw_date, price in rows:
        if not math.isfinite(price) or price <= 0:
            raise ValueError(f"price for {ticker} must be a positive number, got {price}")
        try:
            parsed.append((ticker, date.fromisoformat(raw_date), price))
        except ValueError as exc:
            raise ValueError(
                f"as_of_date for {ticker} must be an ISO date (YYYY-MM-DD), got {raw_date!r}"
            ) from exc
    return upsert_prices(session, parsed, source=SOURCE_MANUAL)


def upsert_prices(
    session: Session, rows: list[PriceRow], source: Optional[str] = None
) -> int:
    """Write prices idempotently: same (ticker, as_of_date) overwrites.

    Uses ORM merge rather than a dialect-specific INSERT ... ON CONFLICT.
    The design sketched ON CONFLICT, but SQLAlchemy exposes it only per
    dialect (postgresql.insert vs sqlite.insert), which would mean tests
    exercise the SQLite branch while production runs the Postgres one --
    the upsert path would never actually be covered where it matters.
    merge() is dialect-neutral, so the tests below run the same code that
    runs against Supabase.

    The trade-off is that merge does a SELECT before the write instead of
    letting the database resolve the conflict in one round trip. That is
    acceptable here: this is a write path invoked a few times a day by a
    scheduled job, not a contended hot path.
    """
    for ticker, as_of_date, price in rows:
        session.merge(
            Price(
                ticker=ticker, as_of_date=as_of_date, price=price,
                price_source=source,
            )
        )
    session.commit()
    return len(rows)


def get_latest_prices(session: Session, tickers: list[str]) -> dict[str, Price]:
    """The newest stored price for each of `tickers`, in one round trip.

    The per-ticker `get_latest_price` is correct but was being called once
    per lot, so a listing cost one statement per position — free against
    sqlite in a test and against docker on localhost, and a real cost only
    against a hosted database, which is the one place nobody profiles.

    Written as a join against a grouped max rather than DISTINCT ON or a
    window function so it runs on both Postgres and the sqlite the tests
    use. Tickers with no row at all are simply absent from the result;
    callers must treat a missing key as "no quote", never as zero.
    """
    if not tickers:
        return {}

    newest = (
        select(Price.ticker, func.max(Price.as_of_date).label("as_of_date"))
        .where(col(Price.ticker).in_(tickers))
        .group_by(Price.ticker)
        .subquery()
    )
    rows = session.exec(
        select(Price).join(
            newest,
            (Price.ticker == newest.c.ticker)
            & (Price.as_of_date == newest.c.as_of_date),
        )
    ).all()
    return {p.ticker: p for p in rows}
