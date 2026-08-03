from __future__ import annotations

import jwt
from fastapi import Depends, HTTPException
from fastapi.security import OAuth2PasswordBearer

from app.core.exceptions import ServiceError
from app.core.security import decode_token
from app.db.models import User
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


async def get_current_admin_user(user: User = Depends(get_current_user)) -> User:
    if user.role != "admin":
        raise ServiceError("Admin access required", status_code=403)
    return user
