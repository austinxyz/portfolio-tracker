from datetime import date
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict
from sqlmodel import Session

from app.auth import get_current_user_id
from app.db import get_session
from app.services.trades import TradeOut, list_trades, record_trade

router = APIRouter(prefix="/api/trades", tags=["trades"])


class TradeIn(BaseModel):
    """The recorded-trade request body.

    extra="forbid" is load-bearing, not tidiness. Without it a mistyped
    field name is dropped before the handler runs, and the write answers
    201 with the value never stored -- on MCP the caller sees success and
    never retries. An unknown key is a STRUCTURAL error and answers 422;
    a value this API dislikes still answers 400. The two are different
    and must not be collapsed.
    """

    model_config = ConfigDict(extra="forbid")

    ticker: str
    account: str
    action: str
    shares: float
    price: float
    trade_date: date
    fees: float = 0.0
    note: str | None = None
    # Only for filling a missing cost basis on a sale, never for replacing
    # one that exists. Declared as a plain optional float: a non-numeric
    # value is a structural problem and Pydantic's 422 is right for it,
    # while "not positive", "not finite", "the lot already has one" and
    # "this is a buy" are state problems the service answers 400 for.
    cost_basis_per_share: float | None = None


class RecordedTrade(BaseModel):
    """The 201 receipt for a recorded trade -- not a ledger row.

    Named apart from the service's TradeOut on purpose: this carries just
    enough to confirm the write, while TradeOut is the full row the ledger
    returns. When both were called TradeOut, the class defined here
    shadowed the imported one and GET answered with {id, shares}.
    """

    id: str
    shares: float


@router.post(
    "",
    status_code=201,
    operation_id="record_trade",
    response_model=RecordedTrade,
    description=(
        "Record a buy or sell. Selling updates the lot's share count and "
        "stores the cost basis behind that sale, so its realised P&L can be "
        "reported later.\n\n"
        "A sale is REFUSED with 400 when the lot has no trustworthy cost "
        "basis -- lots imported directly into the database can have none. "
        "The refusal names `cost_basis_per_share`: re-send the same call "
        "with that set to the per-share acquisition cost of the shares being "
        "sold, and the sale is recorded and the lot's cost basis repaired.\n\n"
        "`cost_basis_per_share` fills a missing cost, it does not replace an "
        "existing one. Supplying it when the lot already has a cost basis, or "
        "on a buy, is refused with 400."
    ),
)
def post_trade(
    body: TradeIn,
    session: Session = Depends(get_session),
    user_id: str = Depends(get_current_user_id),
):
    try:
        trade = record_trade(
            session,
            user_id=user_id,
            ticker=body.ticker,
            account_name=body.account,
            action=body.action,
            shares=body.shares,
            price=body.price,
            trade_date=body.trade_date,
            fees=body.fees,
            note=body.note,
            cost_basis_per_share=body.cost_basis_per_share,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"id": str(trade.id), "shares": trade.shares}


@router.get(
    "",
    operation_id="get_trades",
    response_model=list[TradeOut],
    description=(
        "List recorded trades, newest first. Every filter is optional and "
        "they combine: `ticker`, `account`, the direction `action=buy` or "
        "`action=sell`, and the date range `from` / "
        "`to`, which is inclusive at both ends. A ticker held in more than "
        "one account returns all of them. "
        "Omitting `action` returns both directions -- absent is not a "
        "default direction. It is case-sensitive: `action=BUY` is rejected "
        "with 400, because record_trade will not accept that spelling "
        "either. "
        "gross_amount is shares x price; net_amount adds the fee on a buy "
        "and subtracts it on a sell. Both are magnitudes -- a buy and a "
        "sell carry the same sign, and `action` says which way the money "
        "went, so summing net_amount does not give a net cash position. "
        "Ordering caveat: trades on the same day are ordered by "
        "created_at, which is when the row was INSERTED, not when the "
        "trade was executed. Nothing constrains trade_date at write time, "
        "so a backfilled trade sorts as though it were entered today. The "
        "order is stable between calls; it is not a record of sequence. "
        "created_at is returned so you can check this yourself."
    ),
)
def get_trades(
    ticker: Optional[str] = None,
    account: Optional[str] = None,
    # `from` is a reserved word, so the parameter carries it as an alias.
    # Both are str, never date: annotated as date, Pydantic rejects a bad
    # value before this function runs and answers 422 in its own error
    # shape, and the `except ValueError` below never gets to turn it into
    # the 400 this API promises.
    date_from: Optional[str] = Query(None, alias="from"),
    date_to: Optional[str] = Query(None, alias="to"),
    # str, not Literal["buy", "sell"], for the same reason as the dates
    # above: a typed parameter answers 422 from Pydantic before this
    # function runs, and this API answers 400.
    action: Optional[str] = None,
    session: Session = Depends(get_session),
    user_id: str = Depends(get_current_user_id),
):
    try:
        return list_trades(
            session,
            user_id=user_id,
            ticker=ticker,
            account_name=account,
            date_from=date_from,
            date_to=date_to,
            action=action,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
