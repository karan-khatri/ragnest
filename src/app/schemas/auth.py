from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, ConfigDict, EmailStr, Field


class RegisterRequest(BaseModel):
    email: EmailStr
    # Upper-bounded so a single request can't force an expensive argon2 hash
    # over an arbitrarily large input (a cheap way to burn CPU per request).
    password: str = Field(min_length=8, max_length=128)


class UserPublic(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    email: str
    roles: list[str]
    # Resolved platform permissions this user's roles currently grant - the
    # frontend must gate UI on these, not on role names (role names aren't
    # stable: any role, including seeded ones, can be renamed or deleted).
    permissions: list[str]
    # Lowest (most senior) rank among this user's platform role grants; null
    # if they hold none. Lets the frontend compare "can I manage this role"
    # without a second request. See Role's docstring in db/models.py.
    platform_rank: int | None
    created_at: datetime


class TokenResponse(BaseModel):
    access_token: str
    refresh_token: str
    token_type: str = "bearer"


class RefreshRequest(BaseModel):
    refresh_token: str


class ChangePasswordRequest(BaseModel):
    current_password: str
    password: str = Field(min_length=8, max_length=128)
