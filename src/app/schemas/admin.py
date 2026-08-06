from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, ConfigDict


class AdminUserResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    email: str
    roles: list[str]
    is_active: bool
    created_at: datetime


class UpdateUserRequest(BaseModel):
    is_active: bool | None = None


class UpdateUserRoleRequest(BaseModel):
    role: str  # currently only "platform_admin" is a platform-scoped role
    grant: bool  # True to grant the role, False to revoke it


class RoleChangeAuditResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    actor_id: str | None
    target_user_id: str
    workspace_id: str | None
    role_name: str
    action: str
    created_at: datetime


class AdminWorkspaceResponse(BaseModel):
    id: str
    name: str
    created_by: str
    member_count: int
    created_at: datetime


class RagSettingsResponse(BaseModel):
    """llm_provider: 'ollama' | 'grok'. chunking_strategy: 'char' | 'semantic'.
    embedding_provider: 'ollama' | 'sentence_transformers'. reranker_provider:
    'cross_encoder' | 'none'. Model name fields are free text."""

    llm_provider: str
    llm_model: str
    chunking_strategy: str
    embedding_provider: str
    ollama_embedding_model: str
    st_embedding_model: str
    reranker_provider: str
    rag_reranker_model: str
    updated_at: datetime
    updated_by: str | None
    warning: str | None = None


class PermissionResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    key: str
    description: str


class RoleResponse(BaseModel):
    id: str
    name: str
    scope: str  # "platform" | "workspace"
    # Lower = more senior, 0 = highest authority. See Role's docstring in
    # db/models.py for the full hierarchy rule.
    rank: int
    is_system: bool
    permissions: list[str]


class CreateRoleRequest(BaseModel):
    name: str
    scope: str  # "platform" | "workspace"
    rank: int = 100
    permissions: list[str] = []


class UpdateRoleRequest(BaseModel):
    name: str | None = None
    rank: int | None = None


class UpdateRolePermissionRequest(BaseModel):
    permission: str
    grant: bool  # True to add the permission to the role, False to remove it


class UpdateRagSettingsRequest(BaseModel):
    llm_provider: str | None = None
    llm_model: str | None = None
    chunking_strategy: str | None = None
    embedding_provider: str | None = None
    ollama_embedding_model: str | None = None
    st_embedding_model: str | None = None
    reranker_provider: str | None = None
    rag_reranker_model: str | None = None
