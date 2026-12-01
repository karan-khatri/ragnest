from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, ConfigDict


class AdminUserResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    email: str
    roles: list[str]
    # Most senior rank among their platform roles, null if they hold none. An
    # account can only be changed by someone with a strictly lower number.
    platform_rank: int | None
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


class LLMCallResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    call_type: str
    provider: str
    model: str
    prompt_text: str | None
    response_text: str | None
    prompt_tokens: int | None
    completion_tokens: int | None
    total_tokens: int | None
    latency_ms: int
    cost_usd: float | None
    success: bool
    error_message: str | None
    created_at: datetime


class AdminWorkspaceResponse(BaseModel):
    id: str
    name: str
    created_by: str
    member_count: int
    created_at: datetime


class ModelProviderResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    kind: str  # "llm" | "embedding" | "reranker"
    provider: str
    model_name: str
    display_name: str | None
    base_url: str | None
    secret_env_var: str | None
    config: dict | None
    is_active: bool
    created_at: datetime


class CreateModelProviderRequest(BaseModel):
    kind: str  # "llm" | "embedding" | "reranker" - immutable after creation
    provider: str
    model_name: str
    display_name: str | None = None
    base_url: str | None = None
    # Names an env var holding the API key (e.g. "GROK_API_KEY") - the key
    # itself is never sent to or stored by this API. See ModelProvider's
    # docstring (db/models.py).
    secret_env_var: str | None = None
    config: dict | None = None


class UpdateModelProviderRequest(BaseModel):
    """All-optional PATCH, same present-vs-absent semantics as
    UpdateRagSettingsRequest - kind is deliberately not editable here, see
    update_model_provider()'s docstring."""

    provider: str | None = None
    model_name: str | None = None
    display_name: str | None = None
    base_url: str | None = None
    secret_env_var: str | None = None
    config: dict | None = None
    is_active: bool | None = None


class RagSettingsResponse(BaseModel):
    """A flattened, resolved view of the currently active Pipeline - see
    services/rag_settings.py's RuntimeRagConfig/PipelineDetail for where
    each field actually lives (GenerationConfig/RetrievalConfig/IndexConfig,
    joined through their ModelProvider/PromptTemplate references).
    chunking_strategy: 'char' | 'semantic'. search_type: 'auto' | 'dense' |
    'bm25' | 'hybrid'. response_format: 'markdown' | 'json'."""

    pipeline_id: str
    pipeline_name: str
    pipeline_version: int

    # Generation
    llm_provider_id: str
    llm_provider: str
    llm_model: str
    llm_temperature: float
    llm_top_p: float
    llm_max_tokens: int | None
    system_prompt_id: str | None
    system_prompt: str | None
    response_format: str
    enable_streaming: bool
    enable_citations: bool

    # Retrieval
    rag_top_k: int
    rag_candidate_pool_size: int
    rag_similarity_threshold: float
    search_type: str
    hybrid_alpha: float
    reranker_provider_id: str | None
    reranker_provider: str | None
    reranker_model: str | None
    enable_query_rewrite: bool
    rewrite_prompt_id: str | None
    rewrite_prompt: str | None
    enable_context_compression: bool
    compression_prompt_id: str | None
    compression_prompt: str | None
    enable_multi_query: bool
    multi_query_count: int

    # Indexing
    chunking_strategy: str
    chunk_size: int
    chunk_overlap: int
    semantic_similarity_threshold: float
    embedding_provider_id: str
    embedding_provider: str
    embedding_model: str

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
    # The permissions the requesting user may add to this role; empty if none.
    addable_permissions: list[str]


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
    """All-optional PATCH - each provided field is routed to whichever
    config category owns it (see services/rag_settings.py's _GENERATION_
    FIELDS/_RETRIEVAL_FIELDS/_INDEX_FIELDS) and inserts a new versioned row
    for that category only; untouched categories are reused unchanged."""

    # Generation
    llm_provider_id: str | None = None
    temperature: float | None = None
    top_p: float | None = None
    max_tokens: int | None = None
    system_prompt_id: str | None = None
    response_format: str | None = None
    enable_streaming: bool | None = None
    enable_citations: bool | None = None
    # Retrieval
    top_k: int | None = None
    candidate_pool_size: int | None = None
    similarity_threshold: float | None = None
    search_type: str | None = None
    hybrid_alpha: float | None = None
    reranker_provider_id: str | None = None
    enable_query_rewrite: bool | None = None
    rewrite_prompt_id: str | None = None
    enable_context_compression: bool | None = None
    compression_prompt_id: str | None = None
    enable_multi_query: bool | None = None
    multi_query_count: int | None = None
    # Indexing
    chunking_strategy: str | None = None
    chunk_size: int | None = None
    chunk_overlap: int | None = None
    semantic_similarity_threshold: float | None = None
    embedding_provider_id: str | None = None


class PromptTemplateResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    role: str  # "system" | "rewrite" | "compression" | "classification" | "citation"
    name: str
    content: str
    version: int
    is_active: bool
    created_at: datetime


class CreatePromptTemplateRequest(BaseModel):
    """Creating a template is how prompt "editing" works - see
    PromptTemplate's docstring (db/models.py). Point a Pipeline's
    system_prompt_id/rewrite_prompt_id/compression_prompt_id at the
    returned id (via PATCH /admin/rag-settings) to actually activate it."""

    role: str
    name: str
    content: str


class RebuildIndexStatusResponse(BaseModel):
    status: str  # "idle" | "running" | "completed" | "failed"
    total: int
    processed: int
    failed: int
    message: str | None  # why the rebuild failed
    started_at: datetime | None
    finished_at: datetime | None
