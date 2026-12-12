import jwt
import pytest
from fastapi import HTTPException

from app.auth import get_current_user_id
from app.config import settings


def _token(payload: dict) -> str:
    return jwt.encode(payload, settings.supabase_jwt_secret, algorithm="HS256")


def test_missing_authorization_header_returns_401():
    with pytest.raises(HTTPException) as exc_info:
        get_current_user_id(authorization=None)
    assert exc_info.value.status_code == 401


def test_non_bearer_authorization_header_returns_401():
    with pytest.raises(HTTPException) as exc_info:
        get_current_user_id(authorization="Basic somecreds")
    assert exc_info.value.status_code == 401


def test_invalid_jwt_returns_401():
    bad_token = _token({"sub": "u1", "aud": "authenticated"}) + "tampered"
    with pytest.raises(HTTPException) as exc_info:
        get_current_user_id(authorization=f"Bearer {bad_token}")
    assert exc_info.value.status_code == 401


def test_valid_jwt_returns_sub():
    token = _token({"sub": "u1", "aud": "authenticated"})
    user_id = get_current_user_id(authorization=f"Bearer {token}")
    assert user_id == "u1"


def test_valid_jwt_missing_sub_returns_401():
    token = _token({"aud": "authenticated"})
    with pytest.raises(HTTPException) as exc_info:
        get_current_user_id(authorization=f"Bearer {token}")
    assert exc_info.value.status_code == 401
