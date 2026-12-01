from __future__ import annotations

import uuid
from datetime import UTC, datetime

from sqlalchemy import (
    JSON,
    Boolean,
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


def _utcnow() -> datetime:
    return datetime.now(UTC)


class User(Base):
    __tablename__ = "users"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    email: Mapped[str] = mapped_column(String(255), unique=True, index=True, nullable=False)
    hashed_password: Mapped[str] = mapped_column(String(255), nullable=False)
    # Platform-level roles live in user_platform_roles, not a column here -
    # see Permission/Role/UserPlatformRole below.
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
        String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, onupdate=_utcnow
    )
    # Soft delete: the row (and everything that references it) is recoverable
    # at the DB level, but delete_workspace() purges the underlying S3
    # objects/Weaviate vectors immediately.
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class WorkspaceMembership(Base):
    __tablename__ = "workspace_memberships"
    __table_args__ = (UniqueConstraint("workspace_id", "user_id", name="uq_workspace_member"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    workspace_id: Mapped[str] = mapped_column(
        # The (workspace_id, user_id) unique constraint above already covers
        # lookups filtered by workspace_id alone (leftmost column of a
        # composite btree index) - no separate index needed here.
        String(36), ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False
    )
    user_id: Mapped[str] = mapped_column(
        # NOT covered by the composite unique index above (it's the second
        # column) - needed for "every workspace a user belongs to" lookups.
        String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    # Workspace-level roles live in workspace_membership_roles, not a column
    # here - see Permission/Role/WorkspaceMembershipRole below.
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


class Document(Base):
    __tablename__ = "documents"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    workspace_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True
    )
    conversation_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("conversations.id", ondelete="SET NULL"), nullable=True, index=True
    )
    # NULL means "not part of a curated Knowledge Base" - existing
    # workspace-shared/conversation-private uploads keep working exactly as
    # today; attaching to a KnowledgeBase is an opt-in upgrade, not forced.
    knowledge_base_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("knowledge_bases.id", ondelete="SET NULL"), nullable=True, index=True
    )
    # Traceability: exactly which chunking/embedding recipe produced this
    # document's current vectors - see IndexConfig's docstring. RESTRICT
    # (not SET NULL/CASCADE) because losing this link defeats the point of
    # having it; IndexConfig rows are never deleted, only superseded.
    index_config_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("index_configs.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    # Denormalized convenience: which Pipeline was platform-active at ingest
    # time, for correlation - not required for the reindex-tracking use case
    # (that's index_config_id), so nullable and SET NULL is fine if the
    # referenced Pipeline is ever removed.
    pipeline_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("pipelines.id", ondelete="SET NULL"), nullable=True, index=True
    )
    s3_key: Mapped[str] = mapped_column(String(512), nullable=False)
    original_filename: Mapped[str] = mapped_column(String(255), nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="pending")
    # Which parser produces this document's text: "pymupdf" (fast, flat text,
    # runs in the worker immediately) or "docling" (structured - headings, code,
    # tables - parsed offline on Colab; the document sits in "awaiting_parse"
    # until its parsed JSON is uploaded). Chosen at upload time per document.
    parser: Mapped[str] = mapped_column(
        String(20), nullable=False, default="pymupdf", server_default="pymupdf"
    )
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    chunk_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, onupdate=_utcnow
    )
    # Soft delete - see delete_document() in services/documents.py. The S3
    # object and Weaviate vectors are purged immediately on delete; only
    # this row (and its history) survives.
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class Conversation(Base):
    __tablename__ = "conversations"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    workspace_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True
    )
    # Which Assistant (workspace-scoped binding to a Pipeline/KBs/prompts)
    # this conversation runs through - nullable for now (one default
    # Assistant per workspace covers today's single-assistant product; a
    # NULL falls back to the workspace's default Assistant at resolve time
    # rather than requiring a backfill-and-lock-in). See Assistant's
    # docstring below.
    assistant_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("assistants.id", ondelete="SET NULL"), nullable=True, index=True
    )
    title: Mapped[str | None] = mapped_column(String(255), nullable=True)
    # The model this conversation currently uses for new replies - nullable
    # means "use the active Pipeline's default". Changeable mid-conversation
    # via PATCH /conversations/{id}; see services/rag.py.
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
        String(36), ForeignKey("conversations.id", ondelete="CASCADE"), nullable=False, index=True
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


class ModelProvider(Base):
    """A usable (kind, provider, model) combination - the generic, additive
    replacement for provider-specific columns like ollama_embedding_model/
    st_embedding_model. Adding a new vendor (OpenAI, Voyage, Jina, Cohere,
    ...) is a new row, never a migration. Platform-wide (no workspace_id) -
    a shared catalog every workspace's Pipelines draw from, managed via the
    same platform.rag_settings.manage permission that already gates
    /admin/rag-settings today.

    secret_env_var names the environment variable holding the API key (e.g.
    "GROK_API_KEY") - the key itself never enters the DB, preserving this
    project's existing secrets-stay-in-env posture (see core/config.py).

    Rows are soft-retired (is_active=False), never deleted - historical
    GenerationConfig/RetrievalConfig/IndexConfig rows keep a hard FK
    reference (ondelete=RESTRICT) to whichever provider they were created
    with, for traceability, so a provider can't be dropped out from under
    them."""

    __tablename__ = "model_providers"
    __table_args__ = (
        CheckConstraint("kind IN ('llm', 'embedding', 'reranker')", name="ck_model_provider_kind"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    kind: Mapped[str] = mapped_column(String(20), nullable=False, index=True)
    provider: Mapped[str] = mapped_column(String(50), nullable=False)
    model_name: Mapped[str] = mapped_column(String(255), nullable=False)
    display_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    base_url: Mapped[str | None] = mapped_column(String(512), nullable=True)
    config: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    secret_env_var: Mapped[str | None] = mapped_column(String(100), nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


class PromptCollection(Base):
    """A named, workspace-owned group of PromptTemplate rows (e.g. "Customer
    Support", "Developer") - purely an organizational/UI grouping layer.
    Versioning lives on the individual templates, not the collection."""

    __tablename__ = "prompt_collections"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    workspace_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    created_by: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )


class PromptTemplate(Base):
    """A single versioned prompt. Editing a prompt in the UI inserts a new
    row (new `version`) rather than mutating one in place - the same
    append-only principle as GenerationConfig/RetrievalConfig/IndexConfig
    below, and what "prompt versioning" concretely means at the data layer.
    A GenerationConfig/RetrievalConfig pins one specific template *row* (one
    exact version), not "whichever is currently active" - see their
    docstrings."""

    __tablename__ = "prompt_templates"
    __table_args__ = (
        CheckConstraint(
            "role IN ('system', 'rewrite', 'compression', 'classification', 'citation')",
            name="ck_prompt_template_role",
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    collection_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("prompt_collections.id", ondelete="CASCADE"), nullable=False, index=True
    )
    role: Mapped[str] = mapped_column(String(20), nullable=False)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    created_by: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )


class GenerationConfig(Base):
    """Everything about how an answer is produced from already-retrieved
    context: sampling params, output shape, streaming/citations behavior.
    Platform-wide, versioned by insertion (see Pipeline's docstring) - saving
    a change from the General/Generation tabs inserts a new row, never
    UPDATEs an existing one."""

    __tablename__ = "generation_configs"
    __table_args__ = (
        CheckConstraint("response_format IN ('markdown', 'json')", name="ck_generation_config_format"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    label: Mapped[str | None] = mapped_column(String(255), nullable=True)
    llm_provider_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("model_providers.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    temperature: Mapped[float] = mapped_column(Float, nullable=False, default=0.7)
    top_p: Mapped[float] = mapped_column(Float, nullable=False, default=1.0)
    max_tokens: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # NULL = fall back to the hardcoded _SYSTEM_PROMPT_TEMPLATE in
    # services/rag.py. SET NULL (not RESTRICT) if the referenced template is
    # ever deleted - falling back gracefully beats blocking the deletion.
    system_prompt_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("prompt_templates.id", ondelete="SET NULL"), nullable=True, index=True
    )
    response_format: Mapped[str] = mapped_column(String(20), nullable=False, default="markdown")
    enable_streaming: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    enable_citations: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    created_by: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )


class RetrievalConfig(Base):
    """Everything about how candidates are found and narrowed before
    generation: fusion strategy, reranking, query transformation. Platform-
    wide, versioned by insertion - see GenerationConfig's docstring."""

    __tablename__ = "retrieval_configs"
    __table_args__ = (
        CheckConstraint(
            "search_type IN ('auto', 'dense', 'bm25', 'hybrid')", name="ck_retrieval_config_search_type"
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    label: Mapped[str | None] = mapped_column(String(255), nullable=True)
    top_k: Mapped[int] = mapped_column(Integer, nullable=False, default=5)
    candidate_pool_size: Mapped[int] = mapped_column(Integer, nullable=False, default=40)
    similarity_threshold: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    search_type: Mapped[str] = mapped_column(String(20), nullable=False, default="auto")
    hybrid_alpha: Mapped[float] = mapped_column(Float, nullable=False, default=0.5)
    # NULL = reranking disabled - deliberately no separate enable flag (see
    # ModelProvider's docstring for the "null already means off" reasoning
    # applied here, same as reranker_provider="none" did in the old schema).
    reranker_provider_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("model_providers.id", ondelete="SET NULL"), nullable=True, index=True
    )
    enable_query_rewrite: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    rewrite_prompt_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("prompt_templates.id", ondelete="SET NULL"), nullable=True, index=True
    )
    enable_context_compression: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    compression_prompt_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("prompt_templates.id", ondelete="SET NULL"), nullable=True, index=True
    )
    enable_multi_query: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    multi_query_count: Mapped[int] = mapped_column(Integer, nullable=False, default=3)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    created_by: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )


class IndexConfig(Base):
    """Everything about how a document becomes vectors: chunking + embedding
    choice. The one config category that invalidates already-indexed
    documents when changed - see Document.index_config_id, which snapshots
    exactly which IndexConfig version produced a given document's vectors.
    Platform-wide, versioned by insertion, same as the other configs -
    changing embedding/chunking settings inserts a new row; existing
    documents keep pointing at whichever row was active when they were
    ingested until Rebuild Index reprocesses them."""

    __tablename__ = "index_configs"
    __table_args__ = (
        CheckConstraint("chunking_strategy IN ('char', 'semantic')", name="ck_index_config_chunking"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    label: Mapped[str | None] = mapped_column(String(255), nullable=True)
    chunking_strategy: Mapped[str] = mapped_column(String(20), nullable=False, default="char")
    chunk_size: Mapped[int] = mapped_column(Integer, nullable=False, default=1000)
    chunk_overlap: Mapped[int] = mapped_column(Integer, nullable=False, default=200)
    semantic_similarity_threshold: Mapped[float] = mapped_column(Float, nullable=False, default=0.6)
    embedding_provider_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("model_providers.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    created_by: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )


class Pipeline(Base):
    """The composition root: a named, versioned pointer to exactly one
    GenerationConfig + one RetrievalConfig + one IndexConfig. "Pipeline V1 /
    V2 / V3" is literally rows in this table, not a version number bolted
    onto a mutable settings row. Platform-wide (no workspace_id) - a shared
    catalog; which Pipeline is active for a given workspace is decided by
    that workspace's Assistant(s), not by this table.

    Saving settings from the UI always inserts new rows (a new *_config row
    for whichever category changed, reusing the FK for whichever didn't,
    plus a new Pipeline row) rather than mutating in place - this is what
    makes rollback ("point is_active at an older row"), A/B comparison, and
    document-to-config traceability fall out for free instead of requiring
    separate audit-log machinery. is_active marks the platform-default
    pipeline for workspaces/assistants that haven't been pointed elsewhere;
    once multiple Assistants exist, most callers resolve their own
    Assistant's active_pipeline_id instead of this flag."""

    __tablename__ = "pipelines"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    generation_config_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("generation_configs.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    retrieval_config_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("retrieval_configs.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    index_config_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("index_configs.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    created_by: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )


class KnowledgeBase(Base):
    """A named, workspace-owned collection of Documents, attachable to one or
    more Assistants (see AssistantKnowledgeBase) - the first-class "Support
    KB" / "Documentation KB" concept. Documents with knowledge_base_id=NULL
    remain workspace-shared/conversation-private uploads exactly as before;
    KBs are an opt-in curation layer on top, not a replacement."""

    __tablename__ = "knowledge_bases"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    workspace_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    created_by: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )


class Assistant(Base):
    """A workspace-scoped *binding* record, not a container: it references
    (never owns) exactly one active Pipeline and, optionally, one
    PromptCollection, plus N KnowledgeBases via AssistantKnowledgeBase. It's
    the entry point Conversation.assistant_id resolves against to decide
    behavior. Assistant and Pipeline are peers, not parent/child (Pipeline =
    one retrieve-then-generate composition; a future
    AgentWorkflow = an orchestration of steps, each invoking a Pipeline or a
    Tool) rather than Pipeline being nested inside Assistant.

    is_default marks the one Assistant every workspace gets automatically
    (mirroring create_personal_workspace()'s auto-creation of a workspace on
    registration, one layer down) - today's single-assistant product always
    resolves to this row; multi-assistant creation is a future UI, not built
    in this pass."""

    __tablename__ = "assistants"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    workspace_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    active_pipeline_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("pipelines.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    prompt_collection_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("prompt_collections.id", ondelete="SET NULL"), nullable=True, index=True
    )
    is_default: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    created_by: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )


class AssistantKnowledgeBase(Base):
    """Many-to-many: an Assistant attaches N KnowledgeBases, a KnowledgeBase
    is attachable by N Assistants - same join-table shape as
    WorkspaceMembershipRole above."""

    __tablename__ = "assistant_knowledge_bases"

    assistant_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("assistants.id", ondelete="CASCADE"), primary_key=True
    )
    knowledge_base_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("knowledge_bases.id", ondelete="CASCADE"), primary_key=True, index=True
    )


class Permission(Base):
    """A single grantable capability, e.g. "workspace.manage". See
    services/permissions.py for the full RBAC design - this replaced
    User.role/WorkspaceMembership.role being bare string columns with no
    DB-level validation and no audit trail."""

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
    hold a rank below 0) - a deliberate consequence, not a bug.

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

    # The composite PK below already indexes (role_id, permission_id)
    # together, covering "every permission for role X" lookups (role_id is
    # the leftmost column) - but NOT "every role granting permission Y"
    # (permission_id alone), nor does it help Postgres's FK cascade-delete
    # machinery find matching rows quickly when a Permission is deleted by
    # permission_id - hence the explicit second index.
    role_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("roles.id", ondelete="CASCADE"), primary_key=True
    )
    permission_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("permissions.id", ondelete="CASCADE"), primary_key=True, index=True
    )


class UserPlatformRole(Base):
    """A platform-scoped role grant, e.g. this user is platform_admin."""

    __tablename__ = "user_platform_roles"

    # PK (user_id, role_id) covers "every role for user X" (get_platform_
    # permissions/role_names, get_effective_platform_rank - all filter by
    # user_id). role_id alone (needed when a Role is deleted, to cascade)
    # isn't covered by that composite index's leftmost column - indexed
    # explicitly below.
    user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    role_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("roles.id", ondelete="CASCADE"), primary_key=True, index=True
    )


class WorkspaceMembershipRole(Base):
    """A workspace-scoped role grant, e.g. this membership is
    workspace_owner. Keyed off the membership (not user_id + workspace_id
    directly) so the grant disappears automatically if the membership is
    ever removed."""

    __tablename__ = "workspace_membership_roles"

    # Same reasoning as UserPlatformRole above: the composite PK covers
    # membership_id-based lookups (the hot path), role_id needs its own
    # index for Role-deletion cascades to avoid a sequential scan.
    membership_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("workspace_memberships.id", ondelete="CASCADE"), primary_key=True
    )
    role_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("roles.id", ondelete="CASCADE"), primary_key=True, index=True
    )


class RefreshToken(Base):
    """Server-side record of every issued refresh token, keyed by the JWT's
    own `jti` claim (see core/security.py). A bare stateless JWT can't be
    revoked or single-use-rotated - this table is what makes /auth/refresh
    reject a reused (already-rotated) token, and what /auth/logout and
    password-change actually revoke. The JWT itself remains the source of
    truth for its own signature/expiry; this row is only consulted for
    revocation/rotation state, not to re-derive anything the token already
    carries."""

    __tablename__ = "refresh_tokens"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


class RoleChangeAudit(Base):
    """Append-only log of every role grant/revoke - who did it, to/from whom,
    when. Nothing else in the app kept this before (only text log lines)."""

    __tablename__ = "role_change_audit"
    __table_args__ = (CheckConstraint("action IN ('granted', 'revoked')", name="ck_audit_action"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    actor_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True
    )
    target_user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    workspace_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=True, index=True
    )
    role_name: Mapped[str] = mapped_column(String(50), nullable=False)
    action: Mapped[str] = mapped_column(String(10), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


class QuestionRun(Base):
    """How one chat question was answered: what each step took and whether it
    worked - see services/monitoring.py. Holds no question or answer text, and
    plain ids rather than foreign keys, so measurements outlive a deleted chat."""

    __tablename__ = "question_runs"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    conversation_id: Mapped[str] = mapped_column(String(36), nullable=False)
    workspace_id: Mapped[str] = mapped_column(String(36), nullable=False)
    intent: Mapped[str | None] = mapped_column(String(20), nullable=True)
    llm_provider: Mapped[str | None] = mapped_column(String(50), nullable=True)
    llm_model: Mapped[str | None] = mapped_column(String(255), nullable=True)
    total_ms: Mapped[int] = mapped_column(Integer, nullable=False)
    first_token_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    steps: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)  # step name -> ms
    retrieved: Mapped[int | None] = mapped_column(Integer, nullable=True)
    cited: Mapped[int | None] = mapped_column(Integer, nullable=True)
    success: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, index=True)


class IngestionRun(Base):
    """One attempt at indexing an uploaded document - see services/monitoring.py."""

    __tablename__ = "ingestion_runs"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    document_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    duration_ms: Mapped[int] = mapped_column(Integer, nullable=False)
    success: Mapped[bool] = mapped_column(Boolean, nullable=False)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, index=True)


class LLMCall(Base):
    """Append-only structured log of every LLM/embedding call the pipeline
    makes. prompt_text/response_text stay NULL unless LLM_CALL_CAPTURE_TEXT is
    on - see services/llm_calls.py for how these get written (always
    fire-and-forget, never on the request's critical path)."""

    __tablename__ = "llm_calls"
    __table_args__ = (
        CheckConstraint("call_type IN ('llm', 'embedding', 'rerank')", name="ck_llm_call_type"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    call_type: Mapped[str] = mapped_column(String(10), nullable=False, index=True)
    provider: Mapped[str] = mapped_column(String(50), nullable=False, index=True)
    model: Mapped[str] = mapped_column(String(255), nullable=False, index=True)
    prompt_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    response_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    prompt_tokens: Mapped[int | None] = mapped_column(Integer, nullable=True)
    completion_tokens: Mapped[int | None] = mapped_column(Integer, nullable=True)
    total_tokens: Mapped[int | None] = mapped_column(Integer, nullable=True)
    latency_ms: Mapped[int] = mapped_column(Integer, nullable=False)
    cost_usd: Mapped[float | None] = mapped_column(Float, nullable=True)
    success: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, index=True)
