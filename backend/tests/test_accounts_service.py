import ast
import uuid
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

import pytest
from sqlmodel import Session, SQLModel, create_engine, select

from app.models import Account, Lot, LotStatus, TaxType
from app.services import accounts as accounts_service
from app.services.accounts import create_account, list_accounts


def _session() -> Session:
    engine = create_engine("sqlite://")
    SQLModel.metadata.create_all(engine)
    return Session(engine)


def test_create_account_returns_persisted_account():
    session = _session()
    account = create_account(session, user_id="u1", name="Roth IRA", tax_type="tax_free")
    assert isinstance(account.id, uuid.UUID)
    assert account.user_id == "u1"
    assert account.name == "Roth IRA"
    assert account.tax_type == TaxType.tax_free
    assert isinstance(account.created_at, datetime)


def test_create_account_rejects_unknown_tax_type():
    session = _session()
    with pytest.raises(ValueError) as exc_info:
        create_account(session, user_id="u1", name="X", tax_type="roth")
    message = str(exc_info.value)
    # The caller must be told what IS allowed, not merely that their value wasn't.
    assert "tax_free" in message
    assert "tax_deferred" in message
    assert "taxable" in message


def test_create_account_accepts_each_legal_tax_type():
    session = _session()
    for tax_type in ("tax_free", "tax_deferred", "taxable"):
        account = create_account(
            session, user_id="u1", name=f"acct-{tax_type}", tax_type=tax_type
        )
        assert account.tax_type == TaxType(tax_type)


def test_create_account_rejects_duplicate_name_for_same_user():
    session = _session()
    create_account(session, user_id="u1", name="Chase", tax_type="taxable")
    with pytest.raises(ValueError) as exc_info:
        create_account(session, user_id="u1", name="Chase", tax_type="taxable")
    message = str(exc_info.value)
    assert "Chase" in message
    # The caller gets a sentence, not a database constraint dump.
    assert "IntegrityError" not in message
    assert "UNIQUE constraint" not in message


def test_session_still_usable_after_duplicate_name_failure():
    """A failed create must not brick the session.

    Deliberately reuses ONE session across both calls -- creating a fresh
    session for the second call would make this pass no matter what, which is
    exactly the regression it exists to catch.
    """
    session = _session()
    create_account(session, user_id="u1", name="Chase", tax_type="taxable")
    with pytest.raises(ValueError):
        create_account(session, user_id="u1", name="Chase", tax_type="taxable")

    survivor = create_account(session, user_id="u1", name="Fidelity", tax_type="taxable")
    assert survivor.name == "Fidelity"
    assert session.exec(select(Account).where(Account.name == "Fidelity")).one() is not None


def test_integrity_error_backstop_rolls_back_and_raises_value_error(monkeypatch):
    """The DB constraint -- not the pre-check -- is the source of truth.

    The pre-check has a TOCTOU window: another writer can insert the same
    (user_id, name) between the SELECT and the INSERT. Simulated here by
    neutering the pre-check so the INSERT reaches the UNIQUE constraint. The
    caller must still get the same sentence, and the session must be rolled
    back -- an unrolled-back failed INSERT leaves SQLAlchemy refusing every
    later query on that session.
    """
    from app.services import accounts as accounts_service

    session = _session()
    create_account(session, user_id="u1", name="Chase", tax_type="taxable")

    monkeypatch.setattr(
        accounts_service, "_find_by_name", lambda session, user_id, name: None
    )

    with pytest.raises(ValueError) as exc_info:
        create_account(session, user_id="u1", name="Chase", tax_type="taxable")
    message = str(exc_info.value)
    assert "Chase" in message
    assert "IntegrityError" not in message
    assert "UNIQUE constraint" not in message

    # Session survived the failed INSERT: a plain read still works, and with
    # the pre-check restored a fresh create still commits.
    monkeypatch.undo()
    assert session.exec(select(Account).where(Account.name == "Chase")).one() is not None
    survivor = create_account(session, user_id="u1", name="Fidelity", tax_type="taxable")
    assert survivor.name == "Fidelity"


def test_same_name_allowed_under_different_user_id():
    """Uniqueness is scoped to (user_id, name), not name alone."""
    session = _session()
    first = create_account(session, user_id="u1", name="Chase", tax_type="taxable")
    second = create_account(session, user_id="u2", name="Chase", tax_type="taxable")
    assert first.id != second.id
    assert {a.user_id for a in session.exec(select(Account)).all()} == {"u1", "u2"}


def test_list_accounts_on_empty_db_returns_empty_list():
    session = _session()
    result = list_accounts(session, user_id="u1")
    assert result == []


def test_list_accounts_sorts_by_name():
    session = _session()
    for name in ("Schwab", "Chase", "Fidelity"):
        create_account(session, user_id="u1", name=name, tax_type="taxable")
    assert [a.name for a in list_accounts(session, user_id="u1")] == [
        "Chase",
        "Fidelity",
        "Schwab",
    ]


def _add_lot(session: Session, account: Account, ticker: str, status: LotStatus) -> None:
    session.add(
        Lot(
            user_id=account.user_id,
            account_id=account.id,
            ticker=ticker,
            current_shares=10 if status is LotStatus.active else 0,
            avg_cost=100.0, avg_cost_source="markdown",
            status=status,
        )
    )
    session.commit()


def test_account_with_no_lots_still_listed_with_zero_count():
    """Stands alone on purpose.

    If the active-status filter drifts into the WHERE clause the OUTER JOIN
    collapses to an INNER JOIN and accounts with no lots vanish entirely --
    which is exactly the state a freshly bootstrapped database is in. A mixed
    active/closed fixture would still pass while that bug is present.
    """
    session = _session()
    create_account(session, user_id="u1", name="Empty", tax_type="taxable")
    result = list_accounts(session, user_id="u1")
    assert [a.name for a in result] == ["Empty"]
    assert result[0].position_count == 0


def test_position_count_excludes_closed_lots():
    session = _session()
    account = create_account(session, user_id="u1", name="Chase", tax_type="taxable")
    for ticker in ("NVDA", "AVGO"):
        _add_lot(session, account, ticker, LotStatus.active)
    for ticker in ("AMD", "INTC", "TSLA"):
        _add_lot(session, account, ticker, LotStatus.closed)

    result = list_accounts(session, user_id="u1")
    assert len(result) == 1
    assert result[0].position_count == 2


def test_list_accounts_excludes_other_users_accounts():
    session = _session()
    create_account(session, user_id="u1", name="Mine", tax_type="taxable")
    create_account(session, user_id="u2", name="Theirs", tax_type="taxable")
    assert [a.name for a in list_accounts(session, user_id="u1")] == ["Mine"]
    assert [a.name for a in list_accounts(session, user_id="u2")] == ["Theirs"]


def test_list_accounts_never_calls_get_price():
    """Listing accounts must stay O(accounts), not O(lots-with-a-network-call).

    app.pricing.get_price is per-ticker, uncached, and cannot be given a
    per-call timeout on yfinance 1.5.2 (worst case ~30s of blocking). Any
    amount field on this endpoint would drag that in, so the guard is that the
    function is never reached at all.
    """
    session = _session()
    account = create_account(session, user_id="u1", name="Chase", tax_type="taxable")
    for ticker in ("NVDA", "AVGO"):
        _add_lot(session, account, ticker, LotStatus.active)

    def _explode(*args, **kwargs):
        raise AssertionError("list_accounts must not reach out for prices")

    with patch("app.pricing.get_price", side_effect=_explode) as spy:
        result = list_accounts(session, user_id="u1")

    assert spy.call_count == 0
    assert result[0].position_count == 2
    money_fields = {"market_value", "cost_basis", "unrealized_pnl", "unrealized_pnl_pct"}
    assert money_fields.isdisjoint(vars(result[0]))


def test_accounts_service_module_does_not_depend_on_pricing():
    """Structural backstop for the patch-based guard above.

    `patch("app.pricing.get_price")` only intercepts calls that go through the
    module attribute. A `from app.pricing import get_price` in the service
    would bind the function at import time and sail straight past the patch,
    so assert the dependency simply isn't there.
    """
    tree = ast.parse(Path(accounts_service.__file__).read_text(encoding="utf-8"))
    imported: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            imported.add(node.module)

    assert not any(module.endswith("pricing") for module in imported), imported
    assert not hasattr(accounts_service, "get_price")
