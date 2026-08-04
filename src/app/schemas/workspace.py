from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, ConfigDict, EmailStr


class WorkspaceCreate(BaseModel):
    name: str


class WorkspaceResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    name: str
    created_by: str
    created_at: datetime
    updated_at: datetime


class MembershipResponse(BaseModel):
    user_id: str
    email: str
    role: str
    created_at: datetime


class AddMemberRequest(BaseModel):
    email: EmailStr
