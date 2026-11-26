from __future__ import annotations

import logging
import os
import uuid
from dataclasses import dataclass

from sqlalchemy import select

from app.core.config import get_settings
from app.core.exceptions import ServiceError
from app.db.models import (
    Assistant,
    GenerationConfig,
    IndexConfig,
    ModelProvider,
    Pipeline,
    PromptCollection,
    PromptTemplate,
    RetrievalConfig,
    Workspace,
)
from app.db.session import async_session_factory

logger = logging.getLogger(__name__)

# field name -> which config table it lives on. Used by update_runtime_settings()
# to route a flat PATCH payload to the right config category, and to decide
# which category(ies) actually need a new versioned row.
_GENERATION_FIELDS = {
    "llm_provider_id",
    "temperature",
    "top_p",
    "max_tokens",
    "system_prompt_id",
    "response_format",
    "enable_streaming",
    "enable_citations",
}
_RETRIEVAL_FIELDS = {
    "top_k",
    "candidate_pool_size",
    "similarity_threshold",
    "search_type",
    "hybrid_alpha",
    "reranker_provider_id",
    "enable_query_rewrite",
    "rewrite_prompt_id",
    "enable_context_compression",
    "compression_prompt_id",
    "enable_multi_query",
    "multi_query_count",
}
_INDEX_FIELDS = {
    "chunking_strategy",
    "chunk_size",
    "chunk_overlap",
    "semantic_similarity_threshold",
    "embedding_provider_id",
}

_ALLOWED_VALUES = {
    "response_format": {"markdown", "json"},
    "search_type": {"auto", "dense", "bm25", "hybrid"},
    "chunking_strategy": {"char", "semantic"},
}
# field -> (min, max), both inclusive except top_p (min is exclusive - see
# _validate_changes()).
_RANGE_CONSTRAINTS: dict[str, tuple[float, float]] = {
    "temperature": (0.0, 2.0),
    "top_p": (0.0, 1.0),
    "top_k": (1, 50),
    "candidate_pool_size": (1, 200),
    "similarity_threshold": (0.0, 1.0),
    "hybrid_alpha": (0.0, 1.0),
    "multi_query_count": (2, 5),
    "chunk_size": (100, 8000),
    "semantic_similarity_threshold": (0.0, 1.0),
}


@dataclass(frozen=True)
class RuntimeRagConfig:
    """The in-memory source of truth every hot-path provider factory and the
    retrieval/generation pipeline reads from - a flattened, resolved view of
    the currently active Pipeline (see db/models.py's Pipeline docstring),
    joined through its GenerationConfig/RetrievalConfig/IndexConfig and
    their referenced ModelProviders/PromptTemplates. Set once at startup by
    load_runtime_settings() and refreshed by update_runtime_settings() -
    kept in memory rather than re-resolved from the DB on every request,
    since the reranker/embedding providers load real ML models in their
    constructors and reconstructing them per request would reload a model
    on every single chat message."""

    pipeline_id: str
    # The active IndexConfig's own id - stamped onto Document.index_config_id
    # at ingest time (services/ingestion.py) for traceability. Not otherwise
    # consumed by the chunking/embedding call sites, which just read the
    # resolved chunking_strategy/chunk_size/embedding_provider/embedding_model
    # fields below.
    index_config_id: str
    # Generation
    llm_provider: str
    llm_model: str
    # Per-row overrides of this project's global env-configured defaults
    # (core/config.py's ollama_base_url/grok_base_url/grok_api_key) - None
    # means "use the global default", the same fallback OllamaProvider/
    # GrokProvider/OllamaEmbeddings apply. llm_api_key is resolved from the
    # ModelProvider row's secret_env_var via os.environ *here*, at pipeline
    # resolution time - the secret itself is never written to the DB (see
    # ModelProvider's docstring) and this dataclass is the one place it
    # briefly exists in memory before being handed to the provider client.
    llm_base_url: str | None
    llm_api_key: str | None
    llm_temperature: float
    llm_top_p: float
    llm_max_tokens: int | None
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
    reranker_provider: str | None  # None = disabled
    reranker_model: str | None
    enable_query_rewrite: bool
    rewrite_prompt: str | None
    enable_context_compression: bool
    compression_prompt: str | None
    enable_multi_query: bool
    multi_query_count: int
    # Indexing
    chunking_strategy: str
    chunk_size: int
    chunk_overlap: int
    semantic_similarity_threshold: float
    embedding_provider: str
    embedding_model: str
    embedding_base_url: str | None
    # Resolved from the embedding ModelProvider row's secret_env_var, same as
    # llm_api_key. Defaulted so existing constructors keep working.
    embedding_api_key: str | None = None


@dataclass(frozen=True)
class PipelineDetail:
    """The un-flattened view - every row involved, for the admin API (which
    needs ids/labels/versions, not just resolved values)."""

    pipeline: Pipeline
    generation_config: GenerationConfig
    retrieval_config: RetrievalConfig
    index_config: IndexConfig
    llm_provider: ModelProvider
    embedding_provider: ModelProvider
    reranker_provider: ModelProvider | None
    system_prompt: PromptTemplate | None
    rewrite_prompt: PromptTemplate | None
    compression_prompt: PromptTemplate | None


_current: RuntimeRagConfig | None = None


async def load_runtime_settings() -> RuntimeRagConfig:
    """Seeds default data if none exists yet (fresh DB - see
    seed_default_pipeline()), then resolves and caches the active Pipeline.
    Called once from _bootstrap_infra() before the app starts serving
    requests."""
    global _current
    await seed_default_pipeline()
    _current = await _resolve_active_pipeline()
    logger.info("Loaded runtime RAG settings: pipeline_id=%s", _current.pipeline_id)
    return _current


def get_runtime_settings() -> RuntimeRagConfig:
    if _current is None:
        raise RuntimeError(
            "Runtime RAG settings not loaded - load_runtime_settings() must run during startup "
            "before any provider factory is called."
        )
    return _current


async def seed_default_pipeline() -> None:
    """Idempotent: no-ops if an active Pipeline already exists. On a live
    deployment this was already done once by migration
    fe9923d404e9's data-seeding step; this function exists so a fresh SQLite
    test database - built via Base.metadata.create_all(), which only
    creates empty tables and never runs a migration's data-seeding code -
    still ends up with usable data, exactly the same reason
    services/permissions.py's seed_rbac_defaults() exists and is called
    from tests/conftest.py's test_db fixture."""
    async with async_session_factory() as session:
        existing = (
            await session.execute(select(Pipeline.id).where(Pipeline.is_active.is_(True)))
        ).scalar_one_or_none()
        if existing is not None:
            return

        settings = get_settings()
        # Keyed by (kind, provider, model_name), not just (kind, provider) -
        # there are now 4 "llm"/"ollama" rows below (settings.llm_model plus
        # 3 more available for selection out of the box), and a (kind,
        # provider)-only key would collide, silently pointing the default
        # pipeline at whichever row happened to be seeded last.
        now_providers: dict[tuple[str, str, str], ModelProvider] = {}
        # The 3 extra ollama LLM rows (beyond settings.llm_model) mirror the
        # migration's seed data (fe9923d404e9) - available for selection out
        # of the box, not referenced by the default pipeline itself.
        for kind, provider, model_name in (
            ("llm", "ollama", settings.llm_model),
            ("llm", "ollama", "qwen3:4b"),
            ("llm", "ollama", "gemma3"),
            ("llm", "ollama", "qwen3.5"),
            ("embedding", "ollama", settings.ollama_embedding_model),
            ("embedding", "sentence_transformers", settings.st_embedding_model),
            ("reranker", "cross_encoder", settings.rag_reranker_model),
        ):
            row = ModelProvider(
                id=str(uuid.uuid4()), kind=kind, provider=provider, model_name=model_name, is_active=True
            )
            session.add(row)
            now_providers[(kind, provider, model_name)] = row
        await session.flush()

        generation_config = GenerationConfig(
            id=str(uuid.uuid4()),
            llm_provider_id=now_providers[("llm", "ollama", settings.llm_model)].id,
            temperature=settings.llm_temperature,
            top_p=1.0,
            response_format="markdown",
            enable_streaming=True,
            enable_citations=True,
        )
        retrieval_config = RetrievalConfig(
            id=str(uuid.uuid4()),
            top_k=settings.rag_top_k,
            candidate_pool_size=settings.rag_candidate_pool_size,
            similarity_threshold=0.0,
            search_type="auto",
            hybrid_alpha=0.5,
            reranker_provider_id=now_providers[("reranker", "cross_encoder", settings.rag_reranker_model)].id,
            enable_query_rewrite=True,
            enable_context_compression=True,
            enable_multi_query=False,
            multi_query_count=3,
        )
        index_config = IndexConfig(
            id=str(uuid.uuid4()),
            chunking_strategy=settings.chunking_strategy,
            chunk_size=settings.chunk_size,
            chunk_overlap=settings.chunk_overlap,
            semantic_similarity_threshold=settings.semantic_chunk_similarity_threshold,
            embedding_provider_id=now_providers[("embedding", "ollama", settings.ollama_embedding_model)].id,
        )
        session.add_all([generation_config, retrieval_config, index_config])
        await session.flush()

        pipeline = Pipeline(
            id=str(uuid.uuid4()),
            name="Default Pipeline",
            version=1,
            generation_config_id=generation_config.id,
            retrieval_config_id=retrieval_config.id,
            index_config_id=index_config.id,
            is_active=True,
        )
        session.add(pipeline)
        await session.flush()

        workspace_ids = (await session.execute(select(Workspace.id))).scalars().all()
        for workspace_id in workspace_ids:
            session.add(
                Assistant(
                    id=str(uuid.uuid4()),
                    workspace_id=workspace_id,
                    name="Default Assistant",
                    active_pipeline_id=pipeline.id,
                    is_default=True,
                )
            )

        await session.commit()
    logger.info("Seeded default Pipeline and per-workspace Assistants")


async def _get_active_pipeline_row(session) -> Pipeline:
    pipeline = (
        await session.execute(select(Pipeline).where(Pipeline.is_active.is_(True)))
    ).scalars().first()
    if pipeline is None:
        raise ServiceError("No active Pipeline configured", status_code=500)
    return pipeline


async def _load_pipeline_detail(session, pipeline: Pipeline) -> PipelineDetail:
    generation_config = await session.get(GenerationConfig, pipeline.generation_config_id)
    retrieval_config = await session.get(RetrievalConfig, pipeline.retrieval_config_id)
    index_config = await session.get(IndexConfig, pipeline.index_config_id)
    assert generation_config is not None
    assert retrieval_config is not None
    assert index_config is not None

    llm_provider = await session.get(ModelProvider, generation_config.llm_provider_id)
    embedding_provider = await session.get(ModelProvider, index_config.embedding_provider_id)
    reranker_provider = (
        await session.get(ModelProvider, retrieval_config.reranker_provider_id)
        if retrieval_config.reranker_provider_id
        else None
    )
    system_prompt = (
        await session.get(PromptTemplate, generation_config.system_prompt_id)
        if generation_config.system_prompt_id
        else None
    )
    rewrite_prompt = (
        await session.get(PromptTemplate, retrieval_config.rewrite_prompt_id)
        if retrieval_config.rewrite_prompt_id
        else None
    )
    compression_prompt = (
        await session.get(PromptTemplate, retrieval_config.compression_prompt_id)
        if retrieval_config.compression_prompt_id
        else None
    )
    assert llm_provider is not None
    assert embedding_provider is not None

    return PipelineDetail(
        pipeline=pipeline,
        generation_config=generation_config,
        retrieval_config=retrieval_config,
        index_config=index_config,
        llm_provider=llm_provider,
        embedding_provider=embedding_provider,
        reranker_provider=reranker_provider,
        system_prompt=system_prompt,
        rewrite_prompt=rewrite_prompt,
        compression_prompt=compression_prompt,
    )


def _detail_to_runtime_config(detail: PipelineDetail) -> RuntimeRagConfig:
    return RuntimeRagConfig(
        pipeline_id=detail.pipeline.id,
        index_config_id=detail.index_config.id,
        llm_provider=detail.llm_provider.provider,
        llm_model=detail.llm_provider.model_name,
        llm_base_url=detail.llm_provider.base_url,
        llm_api_key=(
            os.environ.get(detail.llm_provider.secret_env_var)
            if detail.llm_provider.secret_env_var
            else None
        ),
        llm_temperature=detail.generation_config.temperature,
        llm_top_p=detail.generation_config.top_p,
        llm_max_tokens=detail.generation_config.max_tokens,
        system_prompt=detail.system_prompt.content if detail.system_prompt else None,
        response_format=detail.generation_config.response_format,
        enable_streaming=detail.generation_config.enable_streaming,
        enable_citations=detail.generation_config.enable_citations,
        rag_top_k=detail.retrieval_config.top_k,
        rag_candidate_pool_size=detail.retrieval_config.candidate_pool_size,
        rag_similarity_threshold=detail.retrieval_config.similarity_threshold,
        search_type=detail.retrieval_config.search_type,
        hybrid_alpha=detail.retrieval_config.hybrid_alpha,
        reranker_provider=detail.reranker_provider.provider if detail.reranker_provider else None,
        reranker_model=detail.reranker_provider.model_name if detail.reranker_provider else None,
        enable_query_rewrite=detail.retrieval_config.enable_query_rewrite,
        rewrite_prompt=detail.rewrite_prompt.content if detail.rewrite_prompt else None,
        enable_context_compression=detail.retrieval_config.enable_context_compression,
        compression_prompt=detail.compression_prompt.content if detail.compression_prompt else None,
        enable_multi_query=detail.retrieval_config.enable_multi_query,
        multi_query_count=detail.retrieval_config.multi_query_count,
        chunking_strategy=detail.index_config.chunking_strategy,
        chunk_size=detail.index_config.chunk_size,
        chunk_overlap=detail.index_config.chunk_overlap,
        semantic_similarity_threshold=detail.index_config.semantic_similarity_threshold,
        embedding_provider=detail.embedding_provider.provider,
        embedding_model=detail.embedding_provider.model_name,
        embedding_base_url=detail.embedding_provider.base_url,
        embedding_api_key=(
            os.environ.get(detail.embedding_provider.secret_env_var)
            if detail.embedding_provider.secret_env_var
            else None
        ),
    )


async def _resolve_active_pipeline() -> RuntimeRagConfig:
    async with async_session_factory() as session:
        pipeline = await _get_active_pipeline_row(session)
        detail = await _load_pipeline_detail(session, pipeline)
        return _detail_to_runtime_config(detail)


async def get_active_pipeline_detail() -> PipelineDetail:
    """Full, un-flattened view of the active Pipeline - for the admin API."""
    async with async_session_factory() as session:
        pipeline = await _get_active_pipeline_row(session)
        return await _load_pipeline_detail(session, pipeline)


async def list_model_providers(kind: str | None = None, *, active_only: bool = True) -> list[ModelProvider]:
    """active_only=True (the default) is what every pipeline-config dropdown
    wants - only offer providers that can actually be selected. The admin
    provider-management table passes active_only=False so a deactivated row
    is still visible (and reactivatable), not silently hidden."""
    async with async_session_factory() as session:
        stmt = select(ModelProvider)
        if active_only:
            stmt = stmt.where(ModelProvider.is_active.is_(True))
        if kind is not None:
            stmt = stmt.where(ModelProvider.kind == kind)
        return list(
            (await session.execute(stmt.order_by(ModelProvider.kind, ModelProvider.provider)))
            .scalars()
            .all()
        )


_PROVIDERS_BY_KIND = {
    "llm": {"ollama", "grok"},
    "embedding": {"ollama", "sentence_transformers", "voyage"},
    "reranker": {"cross_encoder"},
}


def _validate_provider_for_kind(kind: str, provider: str) -> None:
    if kind not in _PROVIDERS_BY_KIND:
        raise ServiceError(
            f"Invalid kind: {kind!r} (must be one of {sorted(_PROVIDERS_BY_KIND)})", status_code=400
        )
    if provider not in _PROVIDERS_BY_KIND[kind]:
        raise ServiceError(
            f"Invalid provider {provider!r} for kind {kind!r} "
            f"(must be one of {sorted(_PROVIDERS_BY_KIND[kind])})",
            status_code=400,
        )


async def create_model_provider(
    *,
    kind: str,
    provider: str,
    model_name: str,
    display_name: str | None = None,
    base_url: str | None = None,
    secret_env_var: str | None = None,
    config: dict | None = None,
) -> ModelProvider:
    _validate_provider_for_kind(kind, provider)
    async with async_session_factory() as session:
        row = ModelProvider(
            id=str(uuid.uuid4()),
            kind=kind,
            provider=provider,
            model_name=model_name,
            display_name=display_name,
            base_url=base_url,
            secret_env_var=secret_env_var,
            config=config,
            is_active=True,
        )
        session.add(row)
        await session.commit()
        await session.refresh(row)
        return row


async def get_model_provider(provider_id: str) -> ModelProvider:
    async with async_session_factory() as session:
        row = await session.get(ModelProvider, provider_id)
        if row is None:
            raise ServiceError("Model provider not found", status_code=404)
        return row


# Every field an UpdateModelProviderRequest may set, except kind - kind is
# deliberately immutable after creation. Changing it out from under a
# provider that's already pinned by a GenerationConfig/RetrievalConfig/
# IndexConfig as (say) an embedding provider would silently make that
# historical row nonsensical - create a new row instead.
_UPDATABLE_PROVIDER_FIELDS = {
    "provider", "model_name", "display_name", "base_url", "secret_env_var", "config", "is_active",
}


_NULLABLE_PROVIDER_FIELDS = {"display_name", "base_url", "secret_env_var", "config"}


async def update_model_provider(provider_id: str, **changes: object) -> ModelProvider:
    unknown = set(changes) - _UPDATABLE_PROVIDER_FIELDS
    if unknown:
        raise ServiceError(f"Cannot update field(s): {sorted(unknown)}", status_code=400)
    for field, value in changes.items():
        if value is None and field not in _NULLABLE_PROVIDER_FIELDS:
            raise ServiceError(f"{field} cannot be null", status_code=400)

    async with async_session_factory() as session:
        row = await session.get(ModelProvider, provider_id)
        if row is None:
            raise ServiceError("Model provider not found", status_code=404)

        if "provider" in changes:
            new_provider = changes["provider"]
            assert isinstance(new_provider, str)
            _validate_provider_for_kind(row.kind, new_provider)

        for field, value in changes.items():
            setattr(row, field, value)
        await session.commit()
        await session.refresh(row)
        return row


async def delete_model_provider(provider_id: str) -> None:
    """Hard delete - only permitted when nothing references this row, past
    or present. GenerationConfig/IndexConfig already enforce this at the DB
    level (ondelete=RESTRICT), but RetrievalConfig.reranker_provider_id is
    ondelete=SET NULL (reranking-disabled is a legitimate NULL state - see
    RetrievalConfig's docstring), which would otherwise let a delete
    silently erase which reranker an old pipeline version actually used.
    Checking all three explicitly, uniformly, up front gives one consistent
    409 instead of two different DB-constraint failures plus one silent
    data loss."""
    async with async_session_factory() as session:
        row = await session.get(ModelProvider, provider_id)
        if row is None:
            raise ServiceError("Model provider not found", status_code=404)

        gen_ref = select(GenerationConfig.id).where(GenerationConfig.llm_provider_id == provider_id).limit(1)
        idx_ref = select(IndexConfig.id).where(IndexConfig.embedding_provider_id == provider_id).limit(1)
        ret_ref = (
            select(RetrievalConfig.id).where(RetrievalConfig.reranker_provider_id == provider_id).limit(1)
        )
        in_use = (
            (await session.execute(gen_ref)).scalar_one_or_none()
            or (await session.execute(idx_ref)).scalar_one_or_none()
            or (await session.execute(ret_ref)).scalar_one_or_none()
        )
        if in_use:
            raise ServiceError(
                "This provider is referenced by an existing (or past) pipeline configuration and "
                "can't be deleted - deactivate it instead.",
                status_code=409,
            )

        await session.delete(row)
        await session.commit()


_PROMPT_ROLES = {"system", "rewrite", "compression", "classification", "citation"}


async def list_prompt_templates(role: str | None = None) -> list[PromptTemplate]:
    async with async_session_factory() as session:
        stmt = select(PromptTemplate)
        if role is not None:
            stmt = stmt.where(PromptTemplate.role == role)
        return list(
            (await session.execute(stmt.order_by(PromptTemplate.role, PromptTemplate.version.desc())))
            .scalars()
            .all()
        )


async def _get_or_create_prompt_collection(session) -> PromptCollection:
    """PromptCollection is workspace-scoped (an organizational grouping -
    see its docstring), but Pipeline/GenerationConfig/RetrievalConfig - and
    therefore which prompts they can pin - are platform-wide, the same
    footprint as ModelProvider. There's no "platform workspace" concept
    elsewhere in this schema, so prompts managed via the admin RAG-settings
    API are pragmatically homed in a single well-known collection under
    whichever workspace was created first. Revisit if/when prompt
    management needs to be genuinely per-workspace."""
    existing = (
        await session.execute(select(PromptCollection).where(PromptCollection.name == "Platform Defaults"))
    ).scalars().first()
    if existing is not None:
        return existing

    workspace_id = (
        await session.execute(select(Workspace.id).order_by(Workspace.created_at).limit(1))
    ).scalar_one_or_none()
    if workspace_id is None:
        raise ServiceError("No workspace exists yet to own the prompt collection", status_code=400)

    collection = PromptCollection(
        id=str(uuid.uuid4()), workspace_id=workspace_id, name="Platform Defaults"
    )
    session.add(collection)
    await session.flush()
    return collection


async def create_prompt_template(
    role: str, name: str, content: str, created_by: str
) -> PromptTemplate:
    if role not in _PROMPT_ROLES:
        raise ServiceError(f"Invalid role: {role!r} (must be one of {sorted(_PROMPT_ROLES)})", status_code=400)
    if not content.strip():
        raise ServiceError("content cannot be empty", status_code=400)

    async with async_session_factory() as session:
        collection = await _get_or_create_prompt_collection(session)

        current_max_version = (
            await session.execute(
                select(PromptTemplate.version)
                .where(PromptTemplate.collection_id == collection.id, PromptTemplate.role == role)
                .order_by(PromptTemplate.version.desc())
                .limit(1)
            )
        ).scalar_one_or_none()

        template = PromptTemplate(
            id=str(uuid.uuid4()),
            collection_id=collection.id,
            role=role,
            name=name,
            content=content,
            version=(current_max_version or 0) + 1,
            is_active=True,
            created_by=created_by,
        )
        session.add(template)
        await session.commit()
        await session.refresh(template)
        return template


_NULLABLE_FIELDS = {
    "max_tokens", "system_prompt_id", "reranker_provider_id", "rewrite_prompt_id", "compression_prompt_id",
}


def _validate_changes(provided: dict[str, object]) -> None:
    """`provided` only ever contains fields the caller explicitly set (see
    update_runtime_settings()'s docstring on why None is meaningful here,
    not just "unspecified") - a None value for anything not in
    _NULLABLE_FIELDS is a genuine 400, not something to silently skip."""
    for field, value in provided.items():
        if value is None and field not in _NULLABLE_FIELDS:
            raise ServiceError(f"{field} cannot be null", status_code=400)

    for field, allowed in _ALLOWED_VALUES.items():
        if field in provided and provided[field] not in allowed:
            raise ServiceError(
                f"Invalid value for {field}: {provided[field]!r} (must be one of {sorted(allowed)})",
                status_code=400,
            )
    for field, (lo, hi) in _RANGE_CONSTRAINTS.items():
        if field not in provided or provided[field] is None:
            continue
        value = provided[field]
        assert isinstance(value, int | float)
        if field == "top_p":
            if not (0 < value <= hi):
                raise ServiceError("top_p must be greater than 0 and at most 1", status_code=400)
        elif not (lo <= value <= hi):
            raise ServiceError(f"{field} must be between {lo} and {hi}", status_code=400)
    if provided.get("max_tokens") is not None:
        max_tokens = provided["max_tokens"]
        assert isinstance(max_tokens, int)
        if max_tokens < 1:
            raise ServiceError("max_tokens must be at least 1", status_code=400)


def _validate_index_cross_fields(idx_changes: dict[str, object], current: IndexConfig) -> None:
    chunk_size = idx_changes.get("chunk_size", current.chunk_size)
    chunk_overlap = idx_changes.get("chunk_overlap", current.chunk_overlap)
    assert isinstance(chunk_size, int)
    assert isinstance(chunk_overlap, int)
    if chunk_overlap >= chunk_size:
        raise ServiceError("chunk_overlap must be smaller than chunk_size", status_code=400)


def _validate_retrieval_cross_fields(ret_changes: dict[str, object], current: RetrievalConfig) -> None:
    top_k = ret_changes.get("top_k", current.top_k)
    candidate_pool_size = ret_changes.get("candidate_pool_size", current.candidate_pool_size)
    assert isinstance(top_k, int)
    assert isinstance(candidate_pool_size, int)
    if candidate_pool_size < top_k:
        raise ServiceError("candidate_pool_size must be at least top_k", status_code=400)


async def _clone_config(
    session, model_cls: type, current_id: str, changes: dict[str, object], updated_by: str
) -> str:
    """Inserts a new row of model_cls copying every field from the row at
    current_id except id/created_at/created_by, with `changes` applied on
    top - the append-only "editing inserts a new version" pattern every
    config table in this module follows (see Pipeline's docstring in
    db/models.py)."""
    current = await session.get(model_cls, current_id)
    assert current is not None
    data = {
        col.name: getattr(current, col.name)
        for col in model_cls.__table__.columns
        if col.name not in ("id", "created_at", "created_by")
    }
    data.update(changes)
    data["id"] = str(uuid.uuid4())
    data["created_by"] = updated_by
    new_row = model_cls(**data)
    session.add(new_row)
    await session.flush()
    return new_row.id


async def update_runtime_settings(updated_by: str, **changes: object) -> RuntimeRagConfig:
    """Applies a partial update - absent fields are left unchanged, but a
    field that IS present with value None means "clear this to NULL" (e.g.
    reranker_provider_id=None disables reranking), not "unspecified".
    Callers must therefore only pass keys they actually mean to change -
    the admin endpoint achieves this via UpdateRagSettingsRequest.model_
    fields_set, not model_dump(exclude_none=True) (which would make an
    explicit null indistinguishable from an omitted field, and so unable to
    ever clear a nullable field back to NULL once set). Routes each changed
    field to its owning config category (Generation/Retrieval/Index - see
    the _*_FIELDS sets above), and for each category that actually changed,
    inserts a new versioned row (_clone_config()) rather than mutating the
    existing one - then inserts a new Pipeline row composing whichever
    config ids are now current (reused for untouched categories) and flips
    is_active. See Pipeline's docstring in db/models.py for why."""
    provided = dict(changes)
    _validate_changes(provided)

    gen_changes = {k: v for k, v in provided.items() if k in _GENERATION_FIELDS}
    ret_changes = {k: v for k, v in provided.items() if k in _RETRIEVAL_FIELDS}
    idx_changes = {k: v for k, v in provided.items() if k in _INDEX_FIELDS}

    async with async_session_factory() as session:
        active_pipeline = await _get_active_pipeline_row(session)

        generation_config_id = active_pipeline.generation_config_id
        retrieval_config_id = active_pipeline.retrieval_config_id
        index_config_id = active_pipeline.index_config_id

        if ret_changes:
            current_retrieval_config = await session.get(RetrievalConfig, active_pipeline.retrieval_config_id)
            assert current_retrieval_config is not None
            _validate_retrieval_cross_fields(ret_changes, current_retrieval_config)
        if idx_changes:
            current_index_config = await session.get(IndexConfig, active_pipeline.index_config_id)
            assert current_index_config is not None
            _validate_index_cross_fields(idx_changes, current_index_config)

        if gen_changes:
            generation_config_id = await _clone_config(
                session, GenerationConfig, active_pipeline.generation_config_id, gen_changes, updated_by
            )
        if ret_changes:
            retrieval_config_id = await _clone_config(
                session, RetrievalConfig, active_pipeline.retrieval_config_id, ret_changes, updated_by
            )
        if idx_changes:
            index_config_id = await _clone_config(
                session, IndexConfig, active_pipeline.index_config_id, idx_changes, updated_by
            )

        if gen_changes or ret_changes or idx_changes:
            active_pipeline.is_active = False
            new_pipeline = Pipeline(
                id=str(uuid.uuid4()),
                name=active_pipeline.name,
                version=active_pipeline.version + 1,
                generation_config_id=generation_config_id,
                retrieval_config_id=retrieval_config_id,
                index_config_id=index_config_id,
                is_active=True,
                created_by=updated_by,
            )
            session.add(new_pipeline)

        await session.commit()

    global _current
    _current = await _resolve_active_pipeline()
    logger.info("Updated runtime RAG settings (by user %s): %s", updated_by, sorted(provided))
    if idx_changes:
        logger.warning(
            "Index configuration changed (%s) - existing documents won't reflect the new chunking/"
            "embedding settings until reindexed.",
            sorted(idx_changes),
        )
    return _current
