from typing import Optional

from fastapi import APIRouter, Depends, Query
from sqlmodel import Session

from app.auth import get_current_user_id
from app.db import get_session
from app.services.composition import CompositionOut, composition_series

router = APIRouter(prefix="/api/composition", tags=["composition"])


@router.get("", operation_id="get_composition", response_model=CompositionOut)
def composition(
    # A plain `str`, parsed in the service. A stricter type would let
    # Pydantic reject a stale bookmark with a 422 before this function
    # runs, and the answer to a URL nobody can edit is the default cut,
    # not an error page.
    dim: Optional[str] = Query(default=None),
    session: Session = Depends(get_session),
    user_id: str = Depends(get_current_user_id),
) -> CompositionOut:
    """Market value per group, day by day.

    Absolute values only. The share view divides by the day's total in the
    browser, so both views come off ONE series rather than two that could
    disagree.
    """
    return composition_series(
        session,
        user_id=user_id,
        dimension="account" if dim == "account" else "bucket",
    )
