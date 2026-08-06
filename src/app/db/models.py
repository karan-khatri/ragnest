from __future__ import annotations

import uuid
from datetime import datetime, timezone

from sqlalchemy import (
    JSON,
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class User(Base):
    __tablename__ = "users"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    email: Mapped[str] = mapped_column(String(255), unique=True, index=True, nullable=False)
    hashed_password: Mapped[str] = mapped_column(String(255), nullable=False)
    # Platform-level roles live in user_platform_roles, not a column here -
    # see Permission/Role/UserPlatformRole below and docs/DECISIONS.md.
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, onupdate=_utcnow
    )


class Workspace(Base):
    __tablename__ = "workspaces"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    created_by: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, onupdate=_utcnow
    )
    # Soft delete: the row (and everything that references it) is recoverable
    # at the DB level, but delete_workspace() purges the underlying S3
    # objects/Weaviate vectors immediately - see docs/DECISIONS.md.
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class WorkspaceMembership(Base):
    __tablename__ = "workspace_memberships"
    __table_args__ = (UniqueConstraint("workspace_id", "user_id", name="uq_workspace_member"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    workspace_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False
    )
    user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    # Workspace-level roles live in workspace_membership_roles, not a column
    # here - see Permission/Role/WorkspaceMembershipRole below.
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


class Document(Base):
    __tablename__ = "documents"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    workspace_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False
    )
    conversation_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("conversations.id", ondelete="SET NULL"), nullable=True
    )
    s3_key: Mapped[str] = mapped_column(String(512), nullable=False)
    original_filename: Mapped[str] = mapped_column(String(255), nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="pending")
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    chunk_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, onupdate=_utcnow
    )
    # Soft delete - see delete_document() in services/documents.py and
    # docs/DECISIONS.md. The S3 object and Weaviate vectors are purged
    # immediately on delete; only this row (and its history) survives.
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class Conversation(Base):
    __tablename__ = "conversations"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    workspace_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False
    )
    title: Mapped[str | None] = mapped_column(String(255), nullable=True)
    # The model this conversation currently uses for new replies - nullable
    # means "use the platform default from RagRuntimeSettings". Changeable
    # mid-conversation via PATCH /conversations/{id}; see services/rag.py.
    llm_provider: Mapped[str | None] = mapped_column(String(50), nullable=True)
    llm_model: Mapped[str | None] = mapped_column(String(255), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, onupdate=_utcnow
    )
    # Soft delete - see delete_conversation() in services/conversations.py.
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class Message(Base):
    __tablename__ = "messages"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    conversation_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("conversations.id", ondelete="CASCADE"), nullable=False
    )
    role: Mapped[str] = mapped_column(String(20), nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    citations: Mapped[list | None] = mapped_column(JSON, nullable=True)
    # Only populated for role="assistant" - the model that actually generated
    # this specific reply, independent of what the conversation is currently
    # set to (the user may switch models mid-conversation).
    llm_provider: Mapped[str | None] = mapped_column(String(50), nullable=True)
    llm_model: Mapped[str | None] = mapped_column(String(255), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


class RagRuntimeSettings(Base):
    """Single-row table (id is always "default") holding the currently active
    LLM/chunking/embedding/reranker choices - overridable at runtime by an
    admin via /admin/rag-settings, without restarting the app. See
    app/services/rag_settings.py and docs/DECISIONS.md."""

    __tablename__ = "rag_runtime_settings"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default="default")
    llm_provider: Mapped[str] = mapped_column(String(50), nullable=False)
    llm_model: Mapped[str] = mapped_column(String(255), nullable=False)
    chunking_strategy: Mapped[str] = mapped_column(String(50), nullable=False)
    embedding_provider: Mapped[str] = mapped_column(String(50), nullable=False)
    ollama_embedding_model: Mapped[str] = mapped_column(String(255), nullable=False)
    st_embedding_model: Mapped[str] = mapped_column(String(255), nullable=False)
    reranker_provider: Mapped[str] = mapped_column(String(50), nullable=False)
    rag_reranker_model: Mapped[str] = mapped_column(String(255), nullable=False)
    updated_by: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, onupdate=_utcnow
    )


class Permission(Base):
    """A single grantable capability, e.g. "workspace.manage". See
    services/permissions.py and docs/DECISIONS.md for the full RBAC design -
    this replaced User.role/WorkspaceMembership.role being bare string
    columns with no DB-level validation and no audit trail."""

    __tablename__ = "permissions"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    key: Mapped[str] = mapped_column(String(100), unique=True, nullable=False)
    description: Mapped[str] = mapped_column(String(255), nullable=False)


class Role(Base):
    """A named bundle of permissions.

    scope ("platform" | "workspace") determines *where* this role's
    permissions apply and which grant table attaches it to a user:
    platform-scope roles (e.g. "platform_admin") are granted platform-wide
    via UserPlatformRole and only ever consulted by get_platform_permissions().
    workspace-scope roles (e.g. "workspace_owner") are granted within one
    workspace's membership via WorkspaceMembershipRole and only ever
    consulted by get_workspace_permissions() for that workspace - the same
    role is a reusable template grantable independently in every workspace,
    not tied to one. A role's permission keys must match its own scope
    (platform.* only for scope=platform, workspace.* only for scope=
    workspace) - enforced in services/permissions.py, not here.

    rank is the hierarchy/seniority primitive, independent of scope and of
    what permissions the role holds: lower number = more senior, 0 is the
    highest possible authority. An actor can only create/rename/re-rank/
    edit-permissions-of/delete/grant/revoke a role whose rank is strictly
    greater (more junior) than their own effective rank - never a role at
    their own rank or above, even one they hold themselves. This means rank
    0 becomes permanently frozen via the API once assigned (nobody can ever
    hold a rank below 0) - a deliberate consequence, not a bug; see
    docs/DECISIONS.md.

    is_system marks the originally-seeded roles (platform_admin,
    workspace_owner, workspace_member) - purely informational (a "built-in"
    badge in the UI), no longer gates anything: any role, seeded or not, can
    be deleted if the actor's rank permits it. seed_rbac_defaults() self-
    heals a seeded role's rank/permissions/existence on every boot."""

    __tablename__ = "roles"
    __table_args__ = (CheckConstraint("scope IN ('platform', 'workspace')", name="ck_role_scope"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    name: Mapped[str] = mapped_column(String(50), unique=True, nullable=False)
    scope: Mapped[str] = mapped_column(String(20), nullable=False)
    rank: Mapped[int] = mapped_column(Integer, nullable=False, default=100)
    is_system: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)


class RolePermission(Base):
    __tablename__ = "role_permissions"

    role_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("roles.id", ondelete="CASCADE"), primary_key=True
    )
    permission_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("permissions.id", ondelete="CASCADE"), primary_key=True
    )


class UserPlatformRole(Base):
    """A platform-scoped role grant, e.g. this user is platform_admin."""

    __tablename__ = "user_platform_roles"

    user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    role_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("roles.id", ondelete="CASCADE"), primary_key=True
    )


class WorkspaceMembershipRole(Base):
    """A workspace-scoped role grant, e.g. this membership is
    workspace_owner. Keyed off the membership (not user_id + workspace_id
    directly) so the grant disappears automatically if the membership is
    ever removed."""

    __tablename__ = "workspace_membership_roles"

    membership_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("workspace_memberships.id", ondelete="CASCADE"), primary_key=True
    )
    role_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("roles.id", ondelete="CASCADE"), primary_key=True
    )


class RoleChangeAudit(Base):
    """Append-only log of every role grant/revoke - who did it, to/from whom,
    when. Nothing else in the app kept this before (only text log lines)."""

    __tablename__ = "role_change_audit"
    __table_args__ = (CheckConstraint("action IN ('granted', 'revoked')", name="ck_audit_action"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    actor_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    target_user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    workspace_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=True
    )
    role_name: Mapped[str] = mapped_column(String(50), nullable=False)
    action: Mapped[str] = mapped_column(String(10), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
