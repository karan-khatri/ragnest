from __future__ import annotations

import jwt
from fastapi import APIRouter, Depends, Request
from fastapi.security import OAuth2PasswordRequestForm

from app.api.deps import get_current_user
from app.core.exceptions import ServiceError
from app.core.rate_limit import limiter
from app.core.responses import success_response
from app.core.security import create_access_token, decode_refresh_token
from app.db.models import User
from app.schemas.auth import (
    ChangePasswordRequest,
    RefreshRequest,
    RegisterRequest,
    TokenResponse,
    UserPublic,
)
from app.schemas.response import APIResponse
from app.services.permissions import (
    NO_RANK,
    get_effective_platform_rank,
    get_platform_permissions,
    get_platform_role_names,
)
from app.services.refresh_tokens import (
    issue_refresh_token,
    revoke_all_refresh_tokens_for_user,
    revoke_refresh_token,
    rotate_refresh_token,
)
from app.services.users import authenticate_user, change_password, create_user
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
@limiter.limit("5/minute")
async def register(request: Request, payload: RegisterRequest) -> APIResponse[UserPublic]:
    user = await create_user(payload.email, payload.password)
    # Every user needs somewhere to upload/chat immediately - see docs/DECISIONS.md
    # "Auto-backfill migration" entry for why this mirrors what existing users got.
    await create_personal_workspace(user.id)
    return success_response(data=await _to_user_public(user), message="User registered")


@router.post("/login", response_model=TokenResponse, summary="Log in and receive tokens")
@limiter.limit("10/minute")
async def login(
    request: Request, form_data: OAuth2PasswordRequestForm = Depends()
) -> TokenResponse:
    user = await authenticate_user(form_data.username, form_data.password)
    if user is None:
        raise ServiceError("Invalid email or password", status_code=401)

    return TokenResponse(
        access_token=create_access_token(user.id),
        refresh_token=await issue_refresh_token(user.id),
    )


@router.post(
    "/refresh",
    response_model=TokenResponse,
    summary="Exchange a refresh token for a new access + refresh token pair",
)
async def refresh(payload: RefreshRequest) -> TokenResponse:
    try:
        user_id, jti = decode_refresh_token(payload.refresh_token)
    except jwt.InvalidTokenError as exc:
        raise ServiceError("Invalid or expired refresh token", status_code=401) from exc

    # Single-use rotation: the presented token is revoked and a new one
    # issued in its place - a caller that presents it again (e.g. a stolen
    # copy replayed after the legitimate client already rotated) gets None
    # back and is rejected, rather than silently accepted forever like a
    # bare unrotated JWT would be. See services/refresh_tokens.py.
    new_refresh_token = await rotate_refresh_token(user_id, jti)
    if new_refresh_token is None:
        raise ServiceError("Invalid or expired refresh token", status_code=401)

    return TokenResponse(
        access_token=create_access_token(user_id),
        refresh_token=new_refresh_token,
    )


@router.post(
    "/logout",
    response_model=APIResponse[None],
    summary="Revoke a refresh token, ending that session",
)
async def logout(payload: RefreshRequest) -> APIResponse[None]:
    try:
        _, jti = decode_refresh_token(payload.refresh_token)
    except jwt.InvalidTokenError:
        # Already invalid/expired - the caller's goal (this session no
        # longer works) is already true, so there's nothing to revoke and
        # nothing to error about.
        return success_response(message="Logged out")

    await revoke_refresh_token(jti)
    return success_response(message="Logged out")


@router.post(
    "/change-password",
    response_model=APIResponse[None],
    summary="Change the current user's password",
)
@limiter.limit("5/minute")
async def change_my_password(
    request: Request,
    payload: ChangePasswordRequest,
    user: User = Depends(get_current_user),
) -> APIResponse[None]:
    await change_password(user.id, payload.current_password, payload.password)
    # A changed password should end every other session immediately, not
    # just this one and not just once access tokens naturally expire - a
    # stolen-but-not-yet-rotated refresh token stops working right away.
    await revoke_all_refresh_tokens_for_user(user.id)
    return success_response(message="Password changed. You've been logged out of other sessions.")


@router.get("/me", response_model=APIResponse[UserPublic], summary="Get the current user")
async def me(user: User = Depends(get_current_user)) -> APIResponse[UserPublic]:
    return success_response(data=await _to_user_public(user), message="Current user")
