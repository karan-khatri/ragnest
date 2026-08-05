from __future__ import annotations

from collections.abc import Callable, Coroutine

import jwt
from fastapi import Depends, HTTPException
from fastapi.security import OAuth2PasswordBearer

from app.core.exceptions import ServiceError
from app.core.security import decode_token
from app.db.models import User
from app.services.permissions import user_has_platform_permission
from app.services.users import get_user_by_id

oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/api/v1/auth/login")


async def get_current_user(token: str = Depends(oauth2_scheme)) -> User:
    unauthorized = HTTPException(
        status_code=401,
        detail="Not authenticated",
        headers={"WWW-Authenticate": "Bearer"},
    )
    try:
        user_id = decode_token(token, expected_type="access")
    except jwt.InvalidTokenError as exc:
        raise unauthorized from exc

    user = await get_user_by_id(user_id)
    if user is None or not user.is_active:
        raise unauthorized
    return user


def require_platform_permission(permission_key: str) -> Callable[[User], Coroutine[None, None, User]]:
    """Dependency factory - Depends(require_platform_permission("platform.users.manage")).
    Replaces the old binary get_current_admin_user check with a real,
    per-endpoint permission requirement backed by app/services/permissions.py."""

    async def dependency(user: User = Depends(get_current_user)) -> User:
        if not await user_has_platform_permission(user.id, permission_key):
            raise ServiceError("Forbidden", status_code=403)
        return user

    return dependency
