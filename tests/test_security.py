from __future__ import annotations

import jwt
import pytest

from app.core.security import (
    create_access_token,
    create_refresh_token,
    decode_refresh_token,
    decode_token,
    hash_password,
    verify_password,
)


def test_hash_and_verify_password_roundtrip() -> None:
    hashed = hash_password("correct-horse-battery-staple")

    assert verify_password("correct-horse-battery-staple", hashed) is True
    assert verify_password("wrong-password", hashed) is False


def test_access_token_roundtrip() -> None:
    token = create_access_token("user-123")

    assert decode_token(token, expected_type="access") == "user-123"


def test_refresh_token_roundtrip() -> None:
    token = create_refresh_token("user-456", jti="jti-456")

    assert decode_token(token, expected_type="refresh") == "user-456"


def test_decode_refresh_token_returns_user_id_and_jti() -> None:
    token = create_refresh_token("user-456", jti="jti-456")

    assert decode_refresh_token(token) == ("user-456", "jti-456")


def test_decode_refresh_token_rejects_an_access_token() -> None:
    token = create_access_token("user-789")

    with pytest.raises(jwt.InvalidTokenError):
        decode_refresh_token(token)


def test_access_token_rejected_as_refresh() -> None:
    token = create_access_token("user-789")

    with pytest.raises(jwt.InvalidTokenError):
        decode_token(token, expected_type="refresh")


def test_expired_token_is_rejected() -> None:
    from app.core.config import get_settings

    settings = get_settings()
    expired_payload = {"sub": "user-000", "type": "access", "exp": 0}
    expired_token = jwt.encode(
        expired_payload, settings.jwt_secret_key, algorithm=settings.jwt_algorithm
    )

    with pytest.raises(jwt.ExpiredSignatureError):
        decode_token(expired_token, expected_type="access")
