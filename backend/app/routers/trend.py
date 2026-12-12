from typing import Optional

from fastapi import APIRouter, Depends, Query
from sqlmodel import Session

from app.auth import get_current_user_id
from app.db import get_session
from app.services.trend import TrendOut, parse_slice, trend_series

router = APIRouter(prefix="/api/trend", tags=["trend"])


@router.get("", operation_id="get_trend", response_model=TrendOut)
def trend(
    # A plain `str`, parsed in the service. Declaring a stricter type would
    # let Pydantic reject a stale bookmark with a 422 before this function
    # runs, and the answer to a URL nobody can edit is the whole portfolio,
    # not an error page.
    slice: Optional[str] = Query(default=None),
    session: Session = Depends(get_session),
    user_id: str = Depends(get_current_user_id),
) -> TrendOut:
    """The time-weighted return series, against the benchmark.

    Derived on every request. Nothing is cached and nothing is stored: a
    price backfilled today has to make the affected day right on the next
    read, and a stored series would answer with yesterday's number while
    saying nothing about being stale.
    """
    return trend_series(session, user_id=user_id, slice=parse_slice(slice))
