from datetime import date

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlmodel import Session

from app.auth import get_current_user_id
from app.db import get_session
from app.services.prices import record_prices, refresh_prices

router = APIRouter(prefix="/api/prices", tags=["prices"])


class PriceIn(BaseModel):
    ticker: str
    price: float
    # Required, not defaulted: an external fetcher may run after the close in
    # another timezone, so the server cannot infer which trading day the
    # caller actually fetched.
    #
    # Typed as str, not date, for the same reason AccountIn.tax_type is a str:
    # a date-typed field is rejected by Pydantic before the handler runs and
    # surfaces as a 422 carrying pydantic's own error structure, where this
    # capability promises a 400. Parsed in the service.
    as_of_date: str


class RecordPricesIn(BaseModel):
    """Wraps the list in an object rather than taking a bare JSON array.

    Not cosmetic: MCP tool arguments are an object by protocol, and
    fastapi-mcp forwards that object as the request body verbatim. An
    endpoint expecting a top-level array therefore cannot be called over MCP
    at all -- it 422s with "Input should be a valid list" while still
    appearing in tools/list. The wrapper is what makes this tool reachable.
    """

    prices: list[PriceIn]


class RecordPricesOut(BaseModel):
    written: int


@router.post("", operation_id="record_prices", response_model=RecordPricesOut)
def post_prices(
    body: RecordPricesIn,
    session: Session = Depends(get_session),
    user_id: str = Depends(get_current_user_id),
):
    try:
        written = record_prices(
            session, [(row.ticker, row.as_of_date, row.price) for row in body.prices]
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return RecordPricesOut(written=written)


class RefreshPricesOut(BaseModel):
    fetched: list[str]
    failed: list[str]
    # Trading days actually written. The window spans calendar days; this is
    # how many of them had a bar, which is what the caller needs to know.
    trading_days: int = 0


def _parse_day(raw: str | None, name: str) -> date | None:
    """Parse a window bound, or None.

    Declared `str` on the handler and parsed here on purpose: a `date`
    annotation makes Pydantic reject before the function body runs, which
    answers 422 with its own shape instead of the 400 this capability
    promises.
    """
    if raw is None:
        return None
    try:
        return date.fromisoformat(raw)
    except ValueError as exc:
        raise ValueError(
            f"{name} must be an ISO date (YYYY-MM-DD), got {raw!r}"
        ) from exc


@router.post("/refresh", operation_id="refresh_prices", response_model=RefreshPricesOut)
def post_refresh(
    start: str | None = None,
    end: str | None = None,
    session: Session = Depends(get_session),
    user_id: str = Depends(get_current_user_id),
):
    """Fetch prices for every actively-held ticker.

    Returns 200 even when some tickers failed: a partial refresh is a
    completed attempt, not a server error. The failed list is how the caller
    finds out.
    """
    try:
        window_start = _parse_day(start, "start")
        window_end = _parse_day(end, "end")
        if window_start and window_end and window_start > window_end:
            raise ValueError(
                f"start {window_start} is after end {window_end}; "
                "an inverted window would silently fetch nothing"
            )
    except ValueError as exc:
        # 400, not 422: the value parsed as a string fine, it is the DATE
        # that is unusable. Nothing is fetched on a rejected window.
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    result = refresh_prices(session, start=window_start, end=window_end)
    return RefreshPricesOut(
        fetched=result.fetched, failed=result.failed,
        trading_days=result.trading_days,
    )
