import math
import re
from dataclasses import dataclass
from datetime import date as date_cls
from typing import Optional

from sqlmodel import Session, select

from app.market_calendar import market_today
from app.models import Account, Lot, Price
from app.pricing import get_price
from app.services.buckets import get_buckets
from app.services.prices import get_latest_prices, get_prices_on, resolve_day_pair


@dataclass
class PositionOut:
    ticker: str
    account: str
    current_shares: float
    avg_cost: Optional[float]
    cost_basis: float
    market_value: Optional[float]
    unrealized_pnl: Optional[float]
    unrealized_pnl_pct: Optional[float]
    status: str
    # The per-share price behind market_value. Kept alongside the total
    # because setting a stop needs "what is one share worth", not "what is
    # the position worth".
    price: Optional[float]
    # When the price used here was recorded, and how many calendar days ago
    # that is relative to the market's today. Both None when there is no
    # quote at all. Reported rather than judged: no freshness threshold is
    # applied server-side, so callers decide what counts as too old.
    price_as_of: Optional[date_cls]
    price_age_days: Optional[int]
    # Which of the seven buckets this ticker is filed under, or None when
    # nobody has filed it. None, never a string: downstream sums the seven
    # and lists the rest separately, and a value like "other" would quietly
    # become an eighth bucket. Same rule as avg_cost's None above -- an
    # unknown is not a value.
    bucket: Optional[str]
    # The owner's own plan for this position. None means unset, which is
    # distinct from 0 -- a stop of 0 is a real instruction, so the two must
    # never be collapsed.
    stop: Optional[float]
    target1: Optional[float]
    target2: Optional[float]
    #: Whether each level above is actually resting at the broker:
    #: `live`, `planned`, or `unknown`. Per level, because a
    #: one-cancels-other pair commonly rests its upper leg at target2
    #: while target1 is only a plan -- "will this one execute by itself"
    #: is a question about one level, not about the row.
    #:
    #: `unknown` is distinct from `planned` and must stay so: one says
    #: nobody has told us, the other says a decision was made.
    stop_order: Optional[str]
    target1_order: Optional[str]
    target2_order: Optional[str]
    #: When this lot's order information was last gathered. Beside the
    #: states for the same reason price_as_of sits beside price: an order
    #: placed months ago may have filled or lapsed without anyone saying
    #: so, and the figure alone cannot admit that.
    order_as_of: Optional[date_cls]
    # The lot's day-0 baseline date, passed through from lots.opening_date.
    # Deliberately NOT derived from the earliest trade: the rows that carry a
    # baseline create no Trade at all (see the data-import capability), so a
    # lot with a baseline has its first trade *after* it. Falling back to the
    # earliest trade would be systematically late and would still look like a
    # perfectly plausible date, which is the worst shape for a wrong answer.
    # None means "this lot has no baseline", not "unknown" -- record_trade
    # never writes this column, so every newly created lot has None.
    opening_date: Optional[date_cls]
    # The same ticker's close on the previous trading day, and what the day
    # moved. NULL and 0 are different claims and must not be swapped: NULL
    # means there is no comparable prior day (the lot was opened after it),
    # 0 means there is one and the price held steady. Writing NULL as 0 puts
    # a position that cannot be compared into the totals as a flat one.
    #
    # The percentage is measured against that day's MARKET VALUE, not cost.
    # With the two equal, a wrong denominator is indistinguishable from a
    # right one -- which is how a card in this repository once shipped
    # measured from the wrong basis.
    prev_price: Optional[float] = None
    # The day `prev_price` came from. Paired with it: both set or both
    # NULL. The grouped views print "compared against <date>" from this,
    # and the alternative -- having them fetch the portfolio summary for
    # its day_prev_as_of -- would make the date a SECOND request, which is
    # the cross-request drift that summary carries dates to expose.
    prev_price_as_of: Optional[date_cls] = None
    day_change: Optional[float] = None
    day_change_pct: Optional[float] = None


def _to_position_out(
    session: Session,
    lot: Lot,
    account_name: str,
    quote: Optional["Price"] = None,
    prev_price: Optional[float] = None,
    day: Optional[date_cls] = None,
    prev_day: Optional[date_cls] = None,
    bucket: Optional[str] = None,
) -> PositionOut:
    # `quote` lets a caller that already fetched a batch of prices pass one
    # in. Without it this looks up its own, which is right for a single
    # position and was quietly costing one round trip per lot when listing
    # them.
    if quote is None:
        quote = get_price(session, lot.ticker)
    cost_basis = lot.current_shares * (lot.avg_cost or 0)
    if quote is None:
        price = None
        market_value = None
        pnl = None
        pnl_pct = None
        price_as_of = None
        price_age_days = None
    else:
        # Taken straight off the quote. Deriving it as
        # market_value / current_shares would divide by zero on a closed
        # lot, which only surfaces under ?status=all.
        price = quote.price
        market_value = lot.current_shares * quote.price
        pnl = market_value - cost_basis
        pnl_pct = (pnl / cost_basis * 100) if cost_basis else None
        price_as_of = quote.as_of_date
        price_age_days = (market_today() - quote.as_of_date).days

    # Day change needs a price on the previous trading day AND a quote dated
    # the current one. The date check is not redundant: `quote` is this
    # ticker's OWN newest row, which need not be the globally resolved `day`.
    # When today's fetch failed for one ticker -- an ordinary partial-failure
    # outcome -- its newest row IS the previous day, and subtracting it from
    # itself yields exactly 0. That 0 would claim the price held steady when
    # the truth is nobody asked.
    day_change = None
    day_change_pct = None
    comparable = (
        quote is not None and prev_price is not None
        and day is not None and quote.as_of_date == day
    )
    if comparable:
        prev_value = lot.current_shares * prev_price
        day_change = lot.current_shares * quote.price - prev_value
        day_change_pct = (day_change / prev_value * 100) if prev_value else None
    return PositionOut(
        ticker=lot.ticker,
        account=account_name,
        current_shares=lot.current_shares,
        avg_cost=lot.avg_cost,
        cost_basis=cost_basis,
        market_value=market_value,
        unrealized_pnl=pnl,
        unrealized_pnl_pct=pnl_pct,
        bucket=bucket,
        prev_price=prev_price if comparable else None,
        # Same predicate as the price above, deliberately: a date surviving
        # a check the price did not would caption a comparison that never
        # happened.
        prev_price_as_of=prev_day if comparable else None,
        day_change=day_change,
        day_change_pct=day_change_pct,
        status=lot.status.value,
        price=price,
        price_as_of=price_as_of,
        price_age_days=price_age_days,
        stop=lot.stop,
        target1=lot.target1,
        target2=lot.target2,
        stop_order=lot.stop_order,
        target1_order=lot.target1_order,
        target2_order=lot.target2_order,
        order_as_of=lot.order_as_of,
        opening_date=lot.opening_date,
    )


def _find_lot(
    session: Session,
    user_id: str,
    ticker: str,
    account_name: Optional[str],
    status: Optional[str],
) -> Optional[tuple[Lot, Account]]:
    """Locate one lot by ticker, raising if the ticker is ambiguous.

    Shared by the read and write paths on purpose. A second copy of this
    rule would eventually drift, and the drift would be invisible until
    someone held the same ticker in two accounts -- at which point reads
    would report the ambiguity while writes silently picked the first row.
    """
    query = select(Lot, Account).join(Account, Lot.account_id == Account.id).where(
        Lot.user_id == user_id, Lot.ticker == ticker
    )
    if status and status != "all":
        query = query.where(Lot.status == status)
    if account_name:
        query = query.where(Account.name == account_name)
    rows = session.exec(query).all()
    if account_name is None and len(rows) > 1:
        accounts = [account.name for _, account in rows]
        raise ValueError(
            f"{ticker} is held in multiple accounts ({', '.join(accounts)}); specify account"
        )
    if not rows:
        return None
    return rows[0]


def find_active_lot(
    session: Session,
    user_id: str,
    ticker: str,
    account_name: Optional[str] = None,
) -> Optional[tuple[Lot, Account]]:
    """The write path's view: only active lots are addressable.

    Setting a stop on a closed position has no meaning, so those are simply
    not found.
    """
    return _find_lot(session, user_id, ticker, account_name, status="active")


def list_positions(
    session: Session,
    user_id: str,
    status: Optional[str] = "active",
    account_name: Optional[str] = None,
) -> list[PositionOut]:
    """List lots for a user.

    Defaults to active lots only — closed (zero-share) lots contribute
    nothing to market value/P&L but still trigger a yfinance lookup per
    lot, so including them by default wastes a network round trip and
    clutters callers that don't care about closed history. Pass
    status="all" to opt back into every lot regardless of status, or an
    explicit status (e.g. "closed") to filter to just that status.
    """
    query = select(Lot, Account).join(Account, Lot.account_id == Account.id).where(
        Lot.user_id == user_id
    )
    if status and status != "all":
        query = query.where(Lot.status == status)
    if account_name:
        query = query.where(Account.name == account_name)
    rows = session.exec(query).all()
    # One statement for every quote these lots need, rather than one each.
    tickers = [lot.ticker for lot, _ in rows]
    quotes = get_latest_prices(session, tickers)
    # One more statement for the whole batch, not one per lot.
    pair = resolve_day_pair(session)
    prev = get_prices_on(session, tickers, pair[1]) if pair else {}
    # One statement for every bucket these lots need. Per-lot lookups cost
    # nothing on sqlite and on localhost, which is how the last N+1 here
    # survived until it met a hosted database.
    buckets = get_buckets(session, tickers)
    return [
        _to_position_out(
            session, lot, account.name, quotes.get(lot.ticker),
            # Keywords past the quote: a positional list that grew a
            # `prev_day` in the middle would have slid `bucket` into it
            # silently, and both are Optional so nothing would complain.
            prev_price=prev.get(lot.ticker),
            day=pair[0] if pair else None,
            prev_day=pair[1] if pair else None,
            bucket=buckets.get(lot.ticker),
        )
        for lot, account in rows
    ]


def get_position(
    session: Session,
    user_id: str,
    ticker: str,
    account_name: Optional[str] = None,
    status: Optional[str] = "active",
) -> Optional[PositionOut]:
    """Get a single position by ticker.

    Defaults to active lots only, matching list_positions behavior. Closed
    lots are excluded from the ambiguity check — if a ticker is active in
    one account and closed in another, get_position(ticker) returns the
    single active position instead of raising "multiple accounts" error.
    Pass status="all" to consider closed lots when checking for ambiguity,
    or an explicit status to filter to just that status.
    """
    found = _find_lot(session, user_id, ticker, account_name, status)
    if found is None:
        return None
    lot, account = found
    return _to_position_out(session, lot, account.name)


TARGET_FIELDS = ("stop", "target1", "target2")

#: The order-state column that belongs to each level. The database pairs
#: them with a CHECK, so writing one without the other is not a style
#: preference -- it is rejected.
ORDER_FIELD = {name: f"{name}_order" for name in TARGET_FIELDS}

#: Three states, not a boolean. `unknown` is what a caller who named a
#: level and said nothing about an order actually means; recording that as
#: `planned` would assert something they never said, and the page shows
#: the assertion as fact.
ORDER_STATES = ("live", "planned", "unknown")

#: What a level gets when the caller supplies no state for it.
DEFAULT_ORDER_STATE = "unknown"

#: Settable alongside the levels: the three states and the one date.
EXTRA_FIELDS = tuple(ORDER_FIELD.values()) + ("order_as_of",)


#: `YYYY-MM-DD` and nothing else. Checked before `fromisoformat`, which
#: is looser than the format this API documents.
_ISO_DAY = re.compile(r"\d{4}-\d{2}-\d{2}")


def _validated(targets: dict) -> dict:
    """The same fields, checked and normalised. Raises ValueError on a bad
    value so the router answers 400.

    A COPY: editing the caller's dict would make this function's effect
    depend on whether they looked at it afterwards.

    Nothing here is typed at the route instead. A stricter annotation lets
    Pydantic reject before the handler runs and answer 422, which means
    something else -- a malformed request rather than a bad value.
    """
    out = dict(targets)
    for name, value in out.items():
        if value is None:
            continue
        if name in TARGET_FIELDS:
            # math.isfinite first: `nan < 0` is False, so a bare comparison
            # would wave NaN through and it would poison every later use.
            if not math.isfinite(value) or value < 0:
                raise ValueError(
                    f"{name} must be a finite non-negative number, got {value!r}"
                )
        elif name in ORDER_FIELD.values():
            # `not in` alone would also accept a bool, since True == 1 and
            # neither is in the tuple -- but an int reaching here at all is
            # the type error Pydantic is deliberately not catching, so say
            # so with the same 400 rather than a different code.
            if not isinstance(value, str) or value not in ORDER_STATES:
                raise ValueError(
                    f"{name} must be one of {', '.join(ORDER_STATES)}, got {value!r}"
                )
        elif name == "order_as_of" and not isinstance(value, date_cls):
            # The format is checked before parsing. `fromisoformat` also
            # takes "20261017", and accepting a second spelling silently
            # means two callers can disagree about what this API takes.
            if not isinstance(value, str) or not _ISO_DAY.fullmatch(value):
                raise ValueError(
                    f"order_as_of must be an ISO date (YYYY-MM-DD), got {value!r}"
                )
            try:
                out[name] = date_cls.fromisoformat(value)
            except ValueError:
                raise ValueError(
                    f"order_as_of is not a real date: {value!r}"
                ) from None
    return out


def _resolved_order_states(lot: Lot, targets: dict) -> dict[str, Optional[str]]:
    """What each level's state becomes, worked out BEFORE anything is
    written -- so a pairing problem leaves the lot untouched and surfaces
    as a 400 rather than reaching the database as a 500.

    A level and its state are paired by a CHECK, so the two can never be
    written apart; this is where the caller stops having to remember that.
    """
    resolved: dict[str, Optional[str]] = {}
    for level, order_field in ORDER_FIELD.items():
        sets_level = level in targets
        sets_state = order_field in targets
        after = targets[level] if sets_level else getattr(lot, level)
        state = targets[order_field] if sets_state else getattr(lot, order_field)

        if after is None:
            if sets_state and state is not None:
                # Dropping it silently is the shape extra="forbid" exists
                # to prevent: the caller is told it worked and their
                # instruction vanished.
                #
                # The two cases read differently on purpose. Saying "while
                # being cleared" to someone who never mentioned the level
                # describes an action they did not take, and sends them
                # looking for it.
                raise ValueError(
                    f"{order_field} was given while {level} is being cleared; "
                    f"a state describes a level, so clear both or neither"
                    if sets_level
                    else f"{order_field} was given but {level} has no value; "
                    f"a state describes a level, so set the level too"
                )
            resolved[order_field] = None
        elif sets_state and state is None:
            raise ValueError(
                f"{order_field} cannot be cleared while {level} has a value; "
                f"a level without a state is not storable"
            )
        elif state is None:
            # Naming a level and saying nothing about an order means
            # `unknown`. `planned` would assert a decision nobody made.
            resolved[order_field] = DEFAULT_ORDER_STATE
        elif sets_level and not sets_state and targets[level] != getattr(lot, level):
            # The level moved and nobody mentioned the order. A resting
            # order at the old price does not follow the number being
            # edited, so carrying `live` over would have the page assert an
            # order the broker never placed.
            resolved[order_field] = DEFAULT_ORDER_STATE
        else:
            resolved[order_field] = state
    return resolved


def set_position_targets(
    session: Session,
    user_id: str,
    ticker: str,
    account_name: Optional[str] = None,
    **targets: Optional[float],
) -> Optional[PositionOut]:
    """Update the owner's stop / target levels on one position.

    Only the fields actually passed are touched. `**targets` is what carries
    that distinction: a field the caller omitted is absent from the dict, a
    field they passed as None is present with value None and gets cleared.
    Testing `value is not None` instead would make clearing impossible --
    and impossible *silently*, since the caller's None would simply be
    ignored.

    Returns None when the ticker has no active lot; the caller turns that
    into a 404.
    """
    allowed = TARGET_FIELDS + EXTRA_FIELDS
    unrecognised = set(targets) - set(allowed)
    if unrecognised:
        raise ValueError(
            f"unknown field(s) {', '.join(sorted(unrecognised))}; "
            f"expected any of {', '.join(allowed)}"
        )

    checked = _validated(targets)

    found = find_active_lot(session, user_id, ticker, account_name)
    if found is None:
        return None
    lot, account = found

    resolved = _resolved_order_states(lot, checked)

    for name, value in checked.items():
        setattr(lot, name, value)
    for order_field, state in resolved.items():
        setattr(lot, order_field, state)

    session.add(lot)
    session.commit()
    session.refresh(lot)
    return _to_position_out(session, lot, account.name)
