from typing import Any, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict
from sqlmodel import Session

from app.auth import get_current_user_id
from app.db import get_session
from app.services.positions import (
    PositionOut,
    get_position,
    list_positions,
    set_position_targets,
)

router = APIRouter(prefix="/api/positions", tags=["positions"])


@router.get("", operation_id="get_positions", response_model=list[PositionOut])
def get_positions(
    status: Optional[str] = None,
    account: Optional[str] = None,
    session: Session = Depends(get_session),
    user_id: str = Depends(get_current_user_id),
):
    # No `?status=` at all means "use list_positions' default" (active-only).
    # An explicit `?status=all` (or any other value) is forwarded verbatim so
    # callers can still opt into closed lots or every lot.
    kwargs = {"status": status} if status is not None else {}
    return list_positions(session, user_id=user_id, account_name=account, **kwargs)


@router.get("/{ticker}", operation_id="get_position", response_model=PositionOut)
def get_position_endpoint(
    ticker: str,
    account: Optional[str] = None,
    session: Session = Depends(get_session),
    user_id: str = Depends(get_current_user_id),
):
    try:
        position = get_position(session, user_id=user_id, ticker=ticker, account_name=account)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if position is None:
        raise HTTPException(status_code=404, detail=f"no position for {ticker!r}")
    return position


class PositionTargetsIn(BaseModel):
    """Stop / target levels to change on one position.

    Every field is optional, and optional here means two different things
    that must stay distinguishable: leaving a field out keeps whatever is
    stored, while sending it as null clears it. The handler reads
    model_fields_set rather than the values, because a value of None cannot
    tell you which of the two the caller meant.

    extra="forbid" is load-bearing, not tidiness. Pydantic ignores unknown
    keys by default and the handler only reads the three it knows about, so
    a misspelled field would produce 200 OK having changed nothing. Over MCP
    that is the worst outcome available: the model reads success and never
    retries.

    Deliberately not annotated with Field(gt=0): a Pydantic constraint
    rejects before the handler runs and answers 422, where this API answers
    400 with a readable message. Unknown keys are different -- those are a
    malformed request rather than a bad value, so 422 is the right answer
    for them.
    """

    model_config = ConfigDict(extra="forbid")

    stop: Optional[float] = None
    target1: Optional[float] = None
    target2: Optional[float] = None
    # Whether each level is actually resting at the broker, and when the
    # order information was gathered.
    #
    # `Any`, not `str`. `str` looked like it followed the rule -- it keeps
    # Pydantic from parsing a date -- but it still hands TYPE errors to
    # Pydantic, so `{"stop_order": 1}` answered 422 with Pydantic's error
    # shape while `{"stop_order": "resting"}` answered 400 with a readable
    # one. Both are bad values. The two tests that asserted `!= 422` only
    # ever sent strings, so neither noticed.
    #
    # Everything these fields can be wrong about is checked in the service
    # and raised as ValueError, which the handler turns into 400.
    stop_order: Optional[Any] = None
    target1_order: Optional[Any] = None
    target2_order: Optional[Any] = None
    order_as_of: Optional[Any] = None
    account: Optional[str] = None


@router.patch(
    "/{ticker}",
    operation_id="set_position_targets",
    response_model=PositionOut,
    description=(
        "Set stop-loss and target levels on a position, and whether each "
        "one is actually resting at the broker. "
        "Each level takes an optional state: 'live' (really placed), "
        "'planned' (decided but not placed) or 'unknown' (nobody has "
        "said). Naming a level without a state records 'unknown' -- and "
        "re-pricing a level that was 'live' drops it back to 'unknown', "
        "because the broker's order does not follow the number. "
        "`order_as_of` is an ISO date saying when the order information "
        "was gathered. "
        "Send ONLY the fields you want to change -- any field you omit keeps "
        "its current value. To clear a field, send it explicitly as null "
        "(e.g. {\"stop\": null}). Do not send fields you are not changing: "
        "sending null for a field you merely did not want to touch will "
        "erase it. Use `account` only when the same ticker is held in more "
        "than one account."
    ),
)
def patch_position_targets(
    ticker: str,
    body: PositionTargetsIn,
    session: Session = Depends(get_session),
    user_id: str = Depends(get_current_user_id),
):
    # model_fields_set is what carries "which fields did the caller actually
    # send" across to the service. Passing body.stop / body.target1 / ...
    # unconditionally would flatten omitted and null into the same thing, and
    # clearing a level would become impossible.
    provided = {
        name: getattr(body, name)
        for name in (
            "stop", "target1", "target2",
            "stop_order", "target1_order", "target2_order", "order_as_of",
        )
        if name in body.model_fields_set
    }
    try:
        position = set_position_targets(
            session,
            user_id=user_id,
            ticker=ticker,
            account_name=body.account,
            **provided,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if position is None:
        raise HTTPException(status_code=404, detail=f"no active position for {ticker!r}")
    return position
