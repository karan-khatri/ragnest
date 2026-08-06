from __future__ import annotations

import jwt
from fastapi import APIRouter, Depends
from fastapi.security import OAuth2PasswordRequestForm

from app.api.deps import get_current_user
from app.core.exceptions import ServiceError
from app.core.responses import success_response
from app.core.security import create_access_token, create_refresh_token, decode_token
from app.db.models import User
from app.schemas.auth import RefreshRequest, RegisterRequest, TokenResponse, UserPublic
from app.schemas.response import APIResponse
from app.services.permissions import (
    NO_RANK,
    get_effective_platform_rank,
    get_platform_permissions,
    get_platform_role_names,
)
from app.services.users import authenticate_user, create_user
from app.services.workspaces import create_personal_workspace

router = APIRouter(prefix="/auth")


async def _to_user_public(user: User) -> UserPublic:
    roles = await get_platform_role_names(user.id)
    permissions = await get_platform_permissions(user.id)
    rank = await get_effective_platform_rank(user.id)
    return UserPublic(
        id=user.id,
        email=user.email,
        roles=roles,
        permissions=sorted(permissions),
        platform_rank=None if rank == NO_RANK else rank,
        created_at=user.created_at,
    )


@router.post("/register", response_model=APIResponse[UserPublic], summary="Register a new user")
async def register(payload: RegisterRequest) -> APIResponse[UserPublic]:
    user = await create_user(payload.email, payload.password)
    # Every user needs somewhere to upload/chat immediately - see docs/DECISIONS.md
    # "Auto-backfill migration" entry for why this mirrors what existing users got.
    await create_personal_workspace(user.id)
    return success_response(data=await _to_user_public(user), message="User registered")


@router.post("/login", response_model=TokenResponse, summary="Log in and receive tokens")
async def login(form_data: OAuth2PasswordRequestForm = Depends()) -> TokenResponse:
    user = await authenticate_user(form_data.username, form_data.password)
    if user is None:
        raise ServiceError("Invalid email or password", status_code=401)

    return TokenResponse(
        access_token=create_access_token(user.id),
        refresh_token=create_refresh_token(user.id),
    )


@router.post("/refresh", response_model=TokenResponse, summary="Exchange a refresh token")
async def refresh(payload: RefreshRequest) -> TokenResponse:
    try:
        user_id = decode_token(payload.refresh_token, expected_type="refresh")
    except jwt.InvalidTokenError as exc:
        raise ServiceError("Invalid or expired refresh token", status_code=401) from exc

    return TokenResponse(
        access_token=create_access_token(user_id),
        refresh_token=payload.refresh_token,
    )


@router.get("/me", response_model=APIResponse[UserPublic], summary="Get the current user")
async def me(user: User = Depends(get_current_user)) -> APIResponse[UserPublic]:
    return success_response(data=await _to_user_public(user), message="Current user")
