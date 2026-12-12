from fastapi import APIRouter, Depends
from sqlmodel import Session

from app.auth import get_current_user_id
from app.db import get_session
from app.services.ticker_history import TickerHistoryOut, ticker_history

router = APIRouter(prefix="/api/ticker", tags=["ticker"])


@router.get("/{ticker}", operation_id="get_ticker_history", response_model=TickerHistoryOut)
def ticker(
    ticker: str,
    session: Session = Depends(get_session),
    user_id: str = Depends(get_current_user_id),
) -> TickerHistoryOut:
    """One ticker's prices, my fills against them, and a cost line per lot.

    Derived on every request, like the trend series: a price backfilled
    today has to make the affected day right on the next read, and a stored
    answer would report yesterday's figure while saying nothing about being
    stale.

    NOT on the MCP surface. This is a page for a person; the data behind it
    is already reachable through the positions and trades tools.
    """
    return ticker_history(session, user_id=user_id, ticker=ticker.upper())
