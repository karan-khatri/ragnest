from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, ConfigDict, EmailStr


class WorkspaceCreate(BaseModel):
    name: str


class WorkspaceUpdate(BaseModel):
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
    roles: list[str]
    # Resolved workspace permissions and rank this member's roles grant
    # *within this workspace* - lets the frontend answer "what can I do
    # here" (find my own row) and "can I manage this member's roles"
    # (compare workspace_rank) without extra requests. null rank = holds no
    # role in this workspace. See Role's docstring in db/models.py.
    permissions: list[str]
    workspace_rank: int | None
    created_at: datetime


class AddMemberRequest(BaseModel):
    email: EmailStr


class UpdateMembershipRoleRequest(BaseModel):
    role: str  # "workspace_owner" | "workspace_member"
    grant: bool  # True to grant the role, False to revoke it
