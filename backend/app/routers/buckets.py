"""Which bucket a ticker belongs to.

The console is read-only, so this endpoint and the one-off backfill are the
only writers. It mirrors set_position_targets: PUT, an object body, and the
value checked in the service layer rather than by the type system.
"""

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict
from sqlmodel import Session

from app.auth import get_current_user_id
from app.db import get_session
from app.services.buckets import set_ticker_bucket

router = APIRouter(prefix="/api/tickers", tags=["buckets"])


class TickerBucketIn(BaseModel):
    """The bucket to file this ticker under.

    `bucket` is a plain `str`, deliberately. Declaring it as an enum would
    have Pydantic reject an illegal value BEFORE the handler runs, which
    returns 422 with Pydantic's own error structure -- and this capability
    promises 400 for a bad value. The service layer parses it and raises
    ValueError; the handler turns that into 400.

    extra="forbid" is load-bearing, not tidiness: Pydantic drops unknown
    keys by default, so a misspelled field would return 200 having changed
    nothing. Over MCP that is the worst outcome available -- the model
    reads success and never retries.
    """

    model_config = ConfigDict(extra="forbid")

    bucket: str


class TickerBucketOut(BaseModel):
    ticker: str
    bucket: str


@router.put(
    "/{ticker}/bucket",
    operation_id="set_ticker_bucket",
    response_model=TickerBucketOut,
    description=(
        "File a ticker under one of the seven buckets: broad, blue_chip, "
        "thematic, speculative, locked, china, leveraged. The ticker need "
        "not be held yet -- this is a dictionary, not a mirror of the "
        "holdings, and classifying before buying is a normal thing to do."
    ),
)
def set_bucket(
    ticker: str,
    body: TickerBucketIn,
    session: Session = Depends(get_session),
    user_id: str = Depends(get_current_user_id),
) -> TickerBucketOut:
    try:
        row = set_ticker_bucket(session, ticker=ticker, bucket=body.bucket)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return TickerBucketOut(ticker=row.ticker, bucket=row.bucket)
