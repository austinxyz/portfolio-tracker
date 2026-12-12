from datetime import date

from fastapi import APIRouter, Depends, HTTPException
from sqlmodel import Session

from app.auth import get_current_user_id
from app.db import get_session
from app.services.annual import (
    AnnualPerformance,
    BaselineMissing,
    annual_performance,
)
from app.services.portfolio import PortfolioSummaryOut, get_portfolio_summary

# One year for now. Making it a parameter without a second year of data to
# exercise it would ship a branch nobody has run; see annual-rollover.
ANNUAL_AS_OF = date(2026, 1, 1)

router = APIRouter(prefix="/api/portfolio", tags=["portfolio"])


@router.get("/summary", operation_id="get_portfolio_summary", response_model=PortfolioSummaryOut)
def summary(
    session: Session = Depends(get_session),
    user_id: str = Depends(get_current_user_id),
):
    return get_portfolio_summary(session, user_id=user_id)


@router.get(
    "/annual",
    operation_id="get_annual_performance",
    response_model=AnnualPerformance,
)
def annual(
    session: Session = Depends(get_session),
    user_id: str = Depends(get_current_user_id),
):
    """This year's gain, measured from the year-start mark.

    Separate from /summary on purpose: this one can refuse to answer, and
    folding it in would let one absent baseline take down three cards that
    have nothing to do with the year-start mark.
    """
    try:
        return annual_performance(session, user_id=user_id, as_of=ANNUAL_AS_OF)
    except BaselineMissing as exc:
        # 409 rather than 500: the request is fine and the server is fine,
        # the stored data is not yet in a state that can answer it.
        raise HTTPException(status_code=409, detail=str(exc)) from exc
