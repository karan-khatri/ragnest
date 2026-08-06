from __future__ import annotations

import logging
import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import update

from app.core.config import get_settings
from app.core.security import create_refresh_token
from app.db.models import RefreshToken
from app.db.session import async_session_factory

logger = logging.getLogger(__name__)


def _as_utc(value: datetime) -> datetime:
    """SQLite (the test fixture's dialect) doesn't round-trip tzinfo on
    DateTime(timezone=True) columns - a value read back is naive even though
    it was always written in UTC. Postgres (prod) returns it tz-aware
    already, so this is a no-op there. Without it, comparing against
    datetime.now(UTC) raises TypeError on SQLite."""
    return value if value.tzinfo is not None else value.replace(tzinfo=UTC)


async def issue_refresh_token(user_id: str) -> str:
    """Creates a new refresh token, persists its jti so it can later be
    rotated/revoked, and returns the signed JWT."""
    settings = get_settings()
    jti = str(uuid.uuid4())
    expires_at = datetime.now(UTC) + timedelta(days=settings.jwt_refresh_token_expire_days)

    async with async_session_factory() as session:
        session.add(RefreshToken(id=jti, user_id=user_id, expires_at=expires_at))
        await session.commit()

    return create_refresh_token(user_id, jti)


async def rotate_refresh_token(user_id: str, old_jti: str) -> str | None:
    """Single-use rotation: the presented refresh token's jti must still be
    valid (exists, unrevoked, unexpired). If so, it's revoked and a fresh
    token is issued in its place. Returns None - rather than issuing
    anything - if the old token isn't valid: already used once (a replay,
    possibly signalling theft) or revoked by a prior logout/password
    change. Callers (POST /auth/refresh) must treat None as a hard failure,
    not silently fall back to the presented token."""
    async with async_session_factory() as session:
        row = await session.get(RefreshToken, old_jti)
        if (
            row is None
            or row.user_id != user_id
            or row.revoked_at is not None
            or _as_utc(row.expires_at) <= datetime.now(UTC)
        ):
            logger.warning("Refresh token rejected: jti=%s user_id=%s not valid for rotation", old_jti, user_id)
            return None
        row.revoked_at = datetime.now(UTC)
        await session.commit()

    return await issue_refresh_token(user_id)


async def revoke_refresh_token(jti: str) -> None:
    async with async_session_factory() as session:
        row = await session.get(RefreshToken, jti)
        if row is not None and row.revoked_at is None:
            row.revoked_at = datetime.now(UTC)
            await session.commit()


async def revoke_all_refresh_tokens_for_user(user_id: str) -> None:
    """Used on password change, so a stolen-but-unrotated refresh token
    stops working the moment the legitimate owner changes their password -
    not just their access token on its next natural expiry."""
    async with async_session_factory() as session:
        await session.execute(
            update(RefreshToken)
            .where(RefreshToken.user_id == user_id, RefreshToken.revoked_at.is_(None))
            .values(revoked_at=datetime.now(UTC))
        )
        await session.commit()
