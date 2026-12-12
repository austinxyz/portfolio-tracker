import uuid
from dataclasses import dataclass
from datetime import datetime
from typing import Optional

from sqlalchemy import func
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, select

from app.models import Account, Lot, LotStatus, TaxType

_LEGAL_TAX_TYPES = tuple(t.value for t in TaxType)


@dataclass
class AccountOut:
    """An account plus how many open positions it holds.

    Deliberately carries no market value / cost / P&L: filling those in means
    one uncached, un-timeout-able yfinance call per lot (see app/pricing.py),
    which would make listing accounts scale with position count instead of
    account count. Amounts belong to the price-snapshot-store change.
    """

    id: uuid.UUID
    name: str
    tax_type: str
    created_at: datetime
    position_count: int


def _duplicate_name_error(name: str) -> ValueError:
    """The single wording both duplicate-detection paths raise, so callers
    cannot tell the pre-check apart from the constraint backstop."""
    return ValueError(f"an account named {name!r} already exists")


def _find_by_name(session: Session, user_id: str, name: str) -> Optional[Account]:
    return session.exec(
        select(Account).where(Account.user_id == user_id, Account.name == name)
    ).first()


def create_account(session: Session, user_id: str, name: str, tax_type: str) -> Account:
    # Validated here rather than via a Pydantic enum on the request model: an
    # enum-typed field is rejected before the route body runs, which surfaces
    # as a 422 instead of the 400 this capability promises. Same convention as
    # record_trade's `action` check in services/trades.py.
    if tax_type not in _LEGAL_TAX_TYPES:
        raise ValueError(
            f"tax_type must be one of {', '.join(_LEGAL_TAX_TYPES)}, got {tax_type!r}"
        )

    # Checked before any session.add/commit, so the common duplicate case never
    # dirties the session at all (same ordering principle as record_trade).
    if _find_by_name(session, user_id, name) is not None:
        raise _duplicate_name_error(name)

    account = Account(user_id=user_id, name=name, tax_type=TaxType(tax_type))
    session.add(account)
    try:
        session.commit()
    except IntegrityError as exc:
        # UNIQUE(user_id, name) is the real source of truth; the pre-check
        # above only buys a nicer message. Rolling back is not optional: a
        # failed INSERT left un-rolled-back puts the session in "transaction
        # has been rolled back due to a previous exception" state, where every
        # subsequent query on it fails too.
        session.rollback()
        raise _duplicate_name_error(name) from exc
    session.refresh(account)
    return account


def list_accounts(session: Session, user_id: str) -> list[AccountOut]:
    """List a user's accounts with their open-position counts.

    One aggregate query rather than a count per account, and no pricing
    lookups at all -- cost scales with account count, not position count.
    """
    # The active-status filter belongs in the JOIN's ON clause, NOT in WHERE.
    # In WHERE it would discard the NULL-extended rows the OUTER JOIN produces
    # for lot-less accounts, silently turning this into an INNER JOIN and
    # hiding every account that has no positions yet.
    # count(Lot.id) rather than count(*) for the same reason: on a non-matching
    # OUTER JOIN row, Lot.id is NULL and count(<column>) skips it, giving 0,
    # whereas count(*) would count the row itself and report 1.
    rows = session.exec(
        select(Account, func.count(Lot.id))
        .outerjoin(
            Lot,
            (Lot.account_id == Account.id) & (Lot.status == LotStatus.active),
        )
        .where(Account.user_id == user_id)
        .group_by(Account.id)
        .order_by(Account.name)
    ).all()
    return [
        AccountOut(
            id=account.id,
            name=account.name,
            tax_type=account.tax_type.value,
            created_at=account.created_at,
            position_count=position_count,
        )
        for account, position_count in rows
    ]
