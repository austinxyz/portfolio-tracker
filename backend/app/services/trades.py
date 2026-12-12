from dataclasses import dataclass
import math
from datetime import date, datetime
from typing import Optional

from sqlmodel import Session, select

from app.models import Account, Lot, LotStatus, Trade, TradeAction

_ZERO_SHARES_EPSILON = 1e-9


@dataclass
class TradeOut:
    """One recorded trade, with the lot it belongs to resolved to names.

    `ticker` and `account` come from the join rather than the trade row --
    a trade only carries `lot_id`. That id is deliberately not part of this
    shape: nothing else in this API hands out lot UUIDs, and (ticker,
    account) already identifies a lot uniquely.

    `created_at` is here because the ordering contract leans on it as a
    tiebreaker, and it records when the row was *inserted*, not when the
    trade happened. Exposing it is what makes that limitation checkable
    instead of a line in the docs.
    """

    id: str
    ticker: str
    account: str
    action: str
    shares: float
    price: float
    fees: float
    trade_date: date
    note: Optional[str]
    created_at: datetime
    # What the shares came to before fees, and what the trade actually
    # cost or returned once fees are applied. Both are magnitudes, not
    # signed cash flows -- a buy and a sell of the same size have the
    # same sign, and `action` is what says which way the money went.
    # Summing a column of net_amount does not give you a net position.
    gross_amount: float
    net_amount: float
    # The per-share acquisition cost recorded at the moment of the sale,
    # and what that sale made. NULL on buys and on sells recorded before
    # the column existed; realized_pnl is null in exactly those cases, and
    # never 0 -- "no cost record" and "broke even" are different facts.
    cost_basis_per_share: Optional[float]
    realized_pnl: Optional[float]
    # How the shares arrived, where `action` cannot say. NULL is CASH, not
    # unknown -- see models.Trade.kind. Carried here because the annual
    # card splits the year's inflow into cash and vested, and the four EBAY
    # vests are the whole difference between "put in $27.7k less than I
    # took out" and "put in $45.5k less".
    kind: Optional[str]


def _realized_pnl(
    action: TradeAction, shares: float, price: float, fees: float,
    cost_basis_per_share: Optional[float],
) -> Optional[float]:
    """What a sale made, derived rather than stored.

    Stored, the fee convention would be frozen into the data and changing
    it later would mean rewriting history. Kept here, it lives in one
    place, the same way _net_amount does.

    The convention matches the unrealised figures already on the positions
    page: avg_cost and PositionOut.cost_basis both exclude fees, so the
    cost side excludes them here too and the sale's own fees come off the
    proceeds. A buy's fees cannot be apportioned back per share -- doing
    it anyway would invent a number the data does not contain.
    """
    if action is not TradeAction.sell or cost_basis_per_share is None:
        return None
    return (price * shares - fees) - (cost_basis_per_share * shares)


def _net_amount(action: TradeAction, gross: float, fees: float) -> float:
    """Apply fees in the direction the trade went.

    Buying, the fee is on top of what you paid; selling, it comes out of
    what you got. Keeping the convention here means it exists once, with
    a test on it, instead of being re-derived in the console, in whatever
    calls this over MCP, and again in realized P&L -- three places where
    getting the sign backwards moves the number by a few dollars and
    looks like nothing.
    """
    if action is TradeAction.buy:
        return gross + fees
    return gross - fees


def _to_trade_out(trade: Trade, lot: Lot, account: Account) -> TradeOut:
    gross = trade.shares * trade.price
    return TradeOut(
        id=str(trade.id),
        ticker=lot.ticker,
        account=account.name,
        action=trade.action.value,
        shares=trade.shares,
        price=trade.price,
        fees=trade.fees,
        trade_date=trade.trade_date,
        note=trade.note,
        kind=trade.kind,
        created_at=trade.created_at,
        gross_amount=gross,
        net_amount=_net_amount(trade.action, gross, trade.fees),
        cost_basis_per_share=trade.cost_basis_per_share,
        realized_pnl=_realized_pnl(
            trade.action, trade.shares, trade.price, trade.fees,
            trade.cost_basis_per_share,
        ),
    )


def _parse_bound(value: str, label: str) -> date:
    """Parse an ISO date, raising ValueError the route turns into a 400.

    The parsing is here rather than in a Pydantic annotation on purpose.
    Typed as `date`, a bad value is rejected before the handler body ever
    runs and answers 422 in Pydantic's own error shape -- but this API
    answers 400 for a value it does not like, and the handler's
    `except ValueError` never gets a chance.
    """
    try:
        return date.fromisoformat(value)
    except ValueError as exc:
        raise ValueError(f"{label} must be an ISO date (YYYY-MM-DD), got {value!r}") from exc


def _parse_action(value: str) -> TradeAction:
    """Turn the query string's `action` into the enum, raising for anything else.

    Parsed here rather than declared as a Literal on the route for the same
    reason `_parse_bound` is: a typed parameter is rejected by Pydantic
    before the handler body runs, which answers 422 in Pydantic's own error
    shape, and this API answers 400 for a value it does not like.

    Case-sensitive on purpose. Accepting "BUY" would make a spelling legal
    to filter by that record_trade will not accept when writing, so the
    same value would be valid in one direction and invalid in the other.
    """
    try:
        return TradeAction(value)
    except ValueError as exc:
        allowed = " or ".join(a.value for a in TradeAction)
        raise ValueError(f"action must be {allowed}, got {value!r}") from exc


def list_trades(
    session: Session,
    user_id: str,
    ticker: Optional[str] = None,
    account_name: Optional[str] = None,
    date_from: Optional[str] = None,
    date_to: Optional[str] = None,
    action: Optional[str] = None,
) -> list[TradeOut]:
    """Every trade belonging to one user, optionally narrowed.

    The `where` on `Lot.user_id` is the whole of the isolation story:
    `trades` has no `user_id` of its own, so without it this returns every
    user's trades. Under a single user that failure is silent, which is
    why the test suite mutates this predicate away and requires the
    isolation test to go red.

    Ordering is newest-first, because the callers that read this most --
    a person asking what they bought lately, a model reading the first
    few rows -- want the recent end. Anything replaying the ledger
    forward reverses it.

    `created_at` breaks ties within a day, and it is only a tiebreaker.
    `trade_date` is a date, so two trades on the same day have no natural
    order, and `created_at` records when the row was *written*. Since
    `record_trade` puts no constraint on `trade_date`, a trade backfilled
    today sorts as though it happened today. The order is stable across
    calls; it is not a claim about what happened first.

    The filters narrow; they never widen. Each is an extra predicate on
    top of the user check, so no combination of them reaches another
    owner's trades. A ticker held in two accounts returns both -- this is
    a filter, not an address, which is why it does not raise the way
    `find_active_lot` does. An account name that matches nothing returns
    nothing, the same as `list_positions`.

    `date_from` and `date_to` are inclusive on both ends, and an inverted
    pair raises rather than returning nothing: the likely cause is the
    two arguments being swapped, and a caller handed an empty list cannot
    tell that apart from a quarter in which they made no trades.
    """
    start = _parse_bound(date_from, "from") if date_from else None
    end = _parse_bound(date_to, "to") if date_to else None
    # None means "every direction", never a default one -- a filter that
    # quietly meant "buy" when unset would look right on the buy view and
    # wrong nowhere obvious.
    want = _parse_action(action) if action else None
    if start and end and start > end:
        raise ValueError(f"from {start.isoformat()} is after to {end.isoformat()}")

    query = (
        select(Trade, Lot, Account)
        .join(Lot, Trade.lot_id == Lot.id)
        .join(Account, Lot.account_id == Account.id)
        .where(Lot.user_id == user_id)
    )
    if ticker:
        query = query.where(Lot.ticker == ticker)
    if account_name:
        query = query.where(Account.name == account_name)
    if start:
        query = query.where(Trade.trade_date >= start)
    if end:
        query = query.where(Trade.trade_date <= end)
    if want:
        query = query.where(Trade.action == want)
    query = query.order_by(Trade.trade_date.desc(), Trade.created_at.desc())
    return [_to_trade_out(trade, lot, account) for trade, lot, account in session.exec(query).all()]


def _get_account(session: Session, user_id: str, account_name: str) -> Account:
    account = session.exec(
        select(Account).where(Account.user_id == user_id, Account.name == account_name)
    ).first()
    if account is None:
        raise ValueError(f"no account named {account_name!r} for this user")
    return account


def record_trade(
    session: Session,
    user_id: str,
    ticker: str,
    account_name: str,
    action: str,
    shares: float,
    price: float,
    trade_date: date,
    fees: float = 0.0,
    note: Optional[str] = None,
    cost_basis_per_share: Optional[float] = None,
) -> Trade:
    """Record a trade.

    `cost_basis_per_share` fills a gap, it does not override. A sale can
    only be priced against a cost the lot actually knows, and a lot can
    reach avg_cost = 0 two ways: implicit creation before its first buy,
    and scripts/migrate_from_markdown.py, which writes lots and trades
    directly without passing through here. Selling from such a lot would
    otherwise record a cost basis of zero, making realised P&L equal the
    entire proceeds -- a large green gain with nothing to flag it.

    So a sale from a lot with no trustworthy cost is refused, and this
    parameter is how the caller supplies the missing figure. Supplying it
    when the lot already has one is refused too: that direction would make
    this a quiet channel for rewriting cost bases, and the repo has
    already been bitten by a write path that could change a key field
    while answering 2xx.
    """
    if action not in ("buy", "sell"):
        raise ValueError(f"action must be 'buy' or 'sell', got {action!r}")
    if shares <= 0:
        raise ValueError(f"shares must be positive, got {shares}")
    if price <= 0:
        raise ValueError(f"price must be positive, got {price}")

    if cost_basis_per_share is not None:
        # isfinite, not just `> 0`: float('nan') <= 0 is False, so a naive
        # positivity check lets NaN through and it then propagates through
        # every arithmetic result downstream without ever raising.
        if not math.isfinite(cost_basis_per_share) or cost_basis_per_share <= 0:
            raise ValueError(
                "cost_basis_per_share must be a finite positive number, "
                f"got {cost_basis_per_share!r}"
            )
        if action == "buy":
            raise ValueError(
                "cost_basis_per_share does not apply to a buy -- a purchase's "
                "cost basis is its own price. Omit it."
            )

    # All lookups and validation happen before any session.add/commit, so a
    # ValueError never leaves a partial write behind.
    account = _get_account(session, user_id, account_name)
    lot = session.exec(
        select(Lot).where(
            Lot.user_id == user_id, Lot.ticker == ticker, Lot.account_id == account.id
        )
    ).first()

    if lot is None and action == "sell":
        raise ValueError(f"no lot for {ticker} in {account_name}, cannot sell")

    if lot is not None and action == "sell" and shares > lot.current_shares:
        raise ValueError(
            f"cannot sell {shares} shares of {ticker}; only {lot.current_shares} held"
        )

    if action == "sell":
        lot_cost = lot.avg_cost if lot is not None else None
        lot_has_cost = lot_cost is not None and math.isfinite(lot_cost) and lot_cost > 0
        if cost_basis_per_share is not None and lot_has_cost:
            raise ValueError(
                f"{ticker} in {account_name} already has a cost basis of "
                f"{lot_cost}; cost_basis_per_share is for filling a missing "
                "one, not for replacing one. Omit it."
            )
        if cost_basis_per_share is None and not lot_has_cost:
            raise ValueError(
                f"no cost basis recorded for {ticker} in {account_name}, so this "
                "sale's realised P&L cannot be computed. Re-send with "
                "cost_basis_per_share set to the per-share acquisition cost of "
                "the shares being sold."
            )

    if lot is None:
        # Implicit lot creation on a first buy (sell case already raised above).
        lot = Lot(
            user_id=user_id,
            account_id=account.id,
            ticker=ticker,
            opening_shares=0,
            current_shares=0,
            avg_cost=0,
            # Paired with the value by a CHECK since 0011, so this cannot be
            # left out. `recorded` is the honest label: the figure about to
            # be computed below is this ledger's own weighted average, not
            # anything checked against a broker.
            avg_cost_source="recorded",
        )

    recorded_cost_basis: Optional[float] = None

    if action == "buy":
        if lot.status == LotStatus.closed:
            # A closed lot's cost basis no longer reflects an open position —
            # re-entering it is a fresh start, not a continuation of the old
            # holding, so we discard the stale shares/avg_cost rather than
            # blending them into the new buy. opening_* describes the
            # original position that has now been fully realized, so it must
            # be reset too — otherwise a reopened lot carries a stale
            # opening_shares/opening_date/opening_cost_per_share belonging to
            # a position that no longer exists.
            lot.current_shares = 0
            lot.avg_cost = 0
            lot.status = LotStatus.active
            lot.opening_shares = 0
            lot.opening_date = None
            lot.opening_cost_per_share = None
        total_cost = lot.current_shares * (lot.avg_cost or 0) + shares * price
        lot.current_shares += shares
        lot.avg_cost = total_cost / lot.current_shares
        # The average just became this ledger's own arithmetic, so the label
        # follows it. Leaving `broker_sheet` here would be the worst state
        # the source column can hold: a figure nobody checked, wearing a date
        # that says somebody did. 0011's second CHECK also refuses the pair,
        # so a blended value keeping its old date cannot even be stored.
        lot.avg_cost_source = "recorded"
        lot.avg_cost_as_of = None
    else:  # sell
        # Captured before the mutation below. Selling does not move an
        # average cost, so reading it after would give the same answer --
        # but "the cost basis at the moment of the sale" is the thing being
        # recorded, and taking it from the state that existed then is what
        # keeps that true if the sell branch ever gains a step that does
        # touch avg_cost.
        # Either the lot's own figure or the one just supplied to fill the
        # gap -- the checks above guarantee exactly one of them exists.
        recorded_cost_basis = cost_basis_per_share if cost_basis_per_share is not None else lot.avg_cost
        if cost_basis_per_share is not None:
            # Repairing the lot is deliberate and has a visible consequence:
            # this position's unrealised P&L currently equals its whole
            # market value, and after this it will be correct. Recorded as a
            # requirement in the position-tracking delta spec so it does not
            # read as a stray side effect.
            lot.avg_cost = cost_basis_per_share
        lot.current_shares -= shares
        # Compare with an epsilon rather than `== 0`: repeated float
        # subtraction can leave a tiny residual (e.g. 1e-16) instead of an
        # exact zero, which would otherwise leave the lot incorrectly "active".
        if lot.current_shares <= _ZERO_SHARES_EPSILON:
            lot.current_shares = 0
            lot.status = LotStatus.closed

    trade = Trade(
        lot_id=lot.id,
        action=TradeAction(action),
        shares=shares,
        price=price,
        fees=fees,
        trade_date=trade_date,
        note=note,
        # NULL on buys: a buy's cost basis is its own price, and a column
        # that always duplicates another column eventually diverges.
        cost_basis_per_share=recorded_cost_basis,
        # 'recorded' means observed at the moment of the sale rather than
        # derived afterwards -- true whether the figure came off the lot or
        # was supplied by the caller to fill a gap. It is the one value the
        # backfill must never overwrite. The database requires this to be
        # set exactly when the basis is.
        cost_basis_source="recorded" if recorded_cost_basis is not None else None,
    )
    session.add(lot)
    session.add(trade)
    session.commit()
    session.refresh(trade)
    return trade
