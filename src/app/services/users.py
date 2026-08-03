from __future__ import annotations

from sqlalchemy import select

from app.core.exceptions import ServiceError
from app.core.security import hash_password, verify_password
from app.db.models import User
from app.db.session import async_session_factory


async def create_user(email: str, password: str) -> User:
    if await get_user_by_email(email) is not None:
        raise ServiceError("Email already registered", status_code=409)

    user = User(email=email, hashed_password=hash_password(password))
    async with async_session_factory() as session:
        session.add(user)
        await session.commit()
        await session.refresh(user)
    return user


async def get_user_by_email(email: str) -> User | None:
    async with async_session_factory() as session:
        result = await session.execute(select(User).where(User.email == email))
        return result.scalar_one_or_none()


async def get_user_by_id(user_id: str) -> User | None:
    async with async_session_factory() as session:
        return await session.get(User, user_id)


async def authenticate_user(email: str, password: str) -> User | None:
    user = await get_user_by_email(email)
    if user is None or not user.is_active:
        return None
    if not verify_password(password, user.hashed_password):
        return None
    return user
