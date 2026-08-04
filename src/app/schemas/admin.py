from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, ConfigDict


class AdminUserResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    email: str
    role: str
    is_active: bool
    created_at: datetime


class UpdateUserRequest(BaseModel):
    role: str | None = None
    is_active: bool | None = None


class AdminWorkspaceResponse(BaseModel):
    id: str
    name: str
    created_by: str
    member_count: int
    created_at: datetime
