from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlmodel import Session

from app.auth import get_current_user_id
from app.db import get_session
from app.services.accounts import create_account, list_accounts

router = APIRouter(prefix="/api/accounts", tags=["accounts"])


class AccountIn(BaseModel):
    name: str
    # Typed as str, not TaxType, on purpose: an enum-typed field is rejected by
    # Pydantic before the handler body runs, which surfaces as a 422 carrying
    # pydantic's own error structure. This capability promises a 400 whose
    # detail names the three legal values, so validation happens in the
    # service. Same reasoning as TradeIn.action.
    tax_type: str


class AccountOut(BaseModel):
    id: str
    name: str
    tax_type: str
    created_at: datetime


class AccountListItem(AccountOut):
    position_count: int


@router.post("", status_code=201, operation_id="create_account", response_model=AccountOut)
def post_account(
    body: AccountIn,
    session: Session = Depends(get_session),
    user_id: str = Depends(get_current_user_id),
):
    try:
        account = create_account(
            session, user_id=user_id, name=body.name, tax_type=body.tax_type
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return AccountOut(
        id=str(account.id),
        name=account.name,
        tax_type=account.tax_type.value,
        created_at=account.created_at,
    )


@router.get(
    "", operation_id="get_accounts", response_model=list[AccountListItem]
)
def get_accounts(
    session: Session = Depends(get_session),
    user_id: str = Depends(get_current_user_id),
):
    return [
        AccountListItem(
            id=str(account.id),
            name=account.name,
            tax_type=account.tax_type,
            created_at=account.created_at,
            position_count=account.position_count,
        )
        for account in list_accounts(session, user_id=user_id)
    ]
