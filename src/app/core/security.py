from __future__ import annotations

from datetime import UTC, datetime, timedelta

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError

from app.core.config import get_settings

_password_hasher = PasswordHasher()

# A valid hash of an arbitrary, never-used password. Login verifies against
# this when the account doesn't exist (or a real hash isn't otherwise
# available) so the argon2 verify step - the slow part - always runs once,
# regardless of whether the email is registered. See DUMMY_PASSWORD_HASH's
# use in services/users.py.authenticate_user for why: skipping verification
# entirely for a nonexistent/deactivated account makes that rejection
# measurably faster than a wrong-password rejection, letting an attacker
# enumerate valid emails purely from response timing.
DUMMY_PASSWORD_HASH = PasswordHasher().hash("timing-safety-placeholder-never-a-real-password")


def hash_password(password: str) -> str:
    return _password_hasher.hash(password)


def verify_password(password: str, hashed_password: str) -> bool:
    try:
        return _password_hasher.verify(hashed_password, password)
    except VerifyMismatchError:
        return False


def _create_token(
    user_id: str, token_type: str, expires_delta: timedelta, jti: str | None = None
) -> str:
    settings = get_settings()
    now = datetime.now(UTC)
    payload = {
        "sub": user_id,
        "type": token_type,
        "iat": now,
        "exp": now + expires_delta,
    }
    if jti is not None:
        payload["jti"] = jti
    return jwt.encode(payload, settings.jwt_secret_key, algorithm=settings.jwt_algorithm)


def create_access_token(user_id: str) -> str:
    settings = get_settings()
    return _create_token(
        user_id, "access", timedelta(minutes=settings.jwt_access_token_expire_minutes)
    )


def create_refresh_token(user_id: str, jti: str) -> str:
    """jti is required (unlike the access token) - it's the row id in
    RefreshToken (db/models.py), which is what makes rotation/revocation
    possible for an otherwise-stateless JWT. See services/refresh_tokens.py."""
    settings = get_settings()
    return _create_token(
        user_id, "refresh", timedelta(days=settings.jwt_refresh_token_expire_days), jti=jti
    )


def decode_token(token: str, expected_type: str) -> str:
    settings = get_settings()
    payload = jwt.decode(token, settings.jwt_secret_key, algorithms=[settings.jwt_algorithm])
    if payload.get("type") != expected_type:
        raise jwt.InvalidTokenError(f"Expected a {expected_type} token")
    return payload["sub"]  # type: ignore[no-any-return]


def decode_refresh_token(token: str) -> tuple[str, str]:
    """Like decode_token(token, "refresh"), but also returns the jti claim
    every refresh token carries - callers need it to check/rotate/revoke the
    matching RefreshToken row."""
    settings = get_settings()
    payload = jwt.decode(token, settings.jwt_secret_key, algorithms=[settings.jwt_algorithm])
    if payload.get("type") != "refresh":
        raise jwt.InvalidTokenError("Expected a refresh token")
    jti = payload.get("jti")
    if not jti:
        raise jwt.InvalidTokenError("Refresh token is missing its jti claim")
    return payload["sub"], jti
