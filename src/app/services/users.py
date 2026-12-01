from __future__ import annotations

import logging

from sqlalchemy import select

from app.core.exceptions import ServiceError
from app.core.security import DUMMY_PASSWORD_HASH, hash_password, verify_password
from app.db.models import User
from app.db.session import async_session_factory
from app.services.permissions import require_outranks_user

logger = logging.getLogger(__name__)


async def create_user(email: str, password: str) -> User:
    if await get_user_by_email(email) is not None:
        logger.warning("Registration rejected: email %s already registered", email)
        raise ServiceError("Email already registered", status_code=409)

    user = User(email=email, hashed_password=hash_password(password))
    async with async_session_factory() as session:
        session.add(user)
        await session.commit()
        await session.refresh(user)
    logger.info("User registered: id=%s email=%s", user.id, email)
    return user


async def get_user_by_email(email: str) -> User | None:
    async with async_session_factory() as session:
        result = await session.execute(select(User).where(User.email == email))
        return result.scalar_one_or_none()


async def get_user_by_id(user_id: str) -> User | None:
    async with async_session_factory() as session:
        return await session.get(User, user_id)


_MAX_PASSWORD_LENGTH = 128


async def authenticate_user(email: str, password: str) -> User | None:
    # Reject oversized input before it ever reaches argon2: hashing cost
    # scales with input size, so an unbounded password is a cheap per-request
    # CPU-burn vector. Applied before the user lookup so it rejects in the
    # same way regardless of whether the account exists.
    if len(password) > _MAX_PASSWORD_LENGTH:
        logger.warning("Login failed: password exceeds max length for email %s", email)
        return None

    user = await get_user_by_email(email)
    # Always run the (deliberately slow) argon2 verify step exactly once,
    # against a real hash if the account exists or a dummy one if it doesn't -
    # otherwise a nonexistent/deactivated account short-circuits before
    # verification and returns measurably faster than a wrong-password
    # rejection does, letting response timing alone enumerate valid emails.
    password_ok = verify_password(password, user.hashed_password if user else DUMMY_PASSWORD_HASH)

    if user is None:
        logger.warning("Login failed: no user with email %s", email)
        return None
    if not user.is_active:
        logger.warning("Login failed: user %s (id=%s) is deactivated", email, user.id)
        return None
    if not password_ok:
        logger.warning("Login failed: wrong password for user %s (id=%s)", email, user.id)
        return None
    logger.info("Login succeeded: id=%s email=%s", user.id, email)
    return user


async def change_password(user_id: str, current_password: str, new_password: str) -> None:
    async with async_session_factory() as session:
        user = await session.get(User, user_id)
        if user is None:
            raise ServiceError("User not found", status_code=404)
        if not verify_password(current_password, user.hashed_password):
            logger.warning("Password change failed: wrong current password for id=%s", user_id)
            raise ServiceError("Current password is incorrect", status_code=401)
        user.hashed_password = hash_password(new_password)
        await session.commit()
    logger.info("Password changed: id=%s", user_id)


async def list_all_users() -> list[User]:
    async with async_session_factory() as session:
        result = await session.execute(select(User).order_by(User.created_at.asc()))
        return list(result.scalars().all())


async def update_user(actor_id: str, user_id: str, is_active: bool | None = None) -> User:
    """The actor must outrank the user. Role changes go through
    services/permissions.py's grant_platform_role()/revoke_platform_role()
    instead - roles are no longer a column on User."""
    async with async_session_factory() as session:
        user = await session.get(User, user_id)
        if user is None:
            logger.warning("Admin update failed: no user with id=%s", user_id)
            raise ServiceError("User not found", status_code=404)
        await require_outranks_user(session, actor_id, user_id)
        if is_active is not None:
            user.is_active = is_active
        await session.commit()
        await session.refresh(user)
    logger.info("Admin updated user id=%s email=%s is_active=%s", user_id, user.email, is_active)
    return user
