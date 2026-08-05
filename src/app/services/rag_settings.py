from __future__ import annotations

import logging
from dataclasses import dataclass

from app.core.config import get_settings
from app.core.exceptions import ServiceError
from app.db.models import RagRuntimeSettings
from app.db.session import async_session_factory

logger = logging.getLogger(__name__)

_SINGLETON_ID = "default"

_VALID_LLM_PROVIDERS = {"ollama", "grok"}
_VALID_CHUNKING_STRATEGIES = {"char", "semantic"}
_VALID_EMBEDDING_PROVIDERS = {"ollama", "sentence_transformers"}
_VALID_RERANKER_PROVIDERS = {"cross_encoder", "none"}

# field -> allowed values, for fields that are a fixed enum rather than free text.
_ALLOWED_VALUES = {
    "llm_provider": _VALID_LLM_PROVIDERS,
    "chunking_strategy": _VALID_CHUNKING_STRATEGIES,
    "embedding_provider": _VALID_EMBEDDING_PROVIDERS,
    "reranker_provider": _VALID_RERANKER_PROVIDERS,
}


@dataclass(frozen=True)
class RuntimeRagConfig:
    llm_provider: str
    llm_model: str
    chunking_strategy: str
    embedding_provider: str
    ollama_embedding_model: str
    st_embedding_model: str
    reranker_provider: str
    rag_reranker_model: str


# The in-memory source of truth for the running process, set once at startup
# by load_runtime_settings() and kept current by update_runtime_settings() -
# see docs/DECISIONS.md for why this isn't re-read from the DB per request.
_current: RuntimeRagConfig | None = None


def _row_to_config(row: RagRuntimeSettings) -> RuntimeRagConfig:
    return RuntimeRagConfig(
        llm_provider=row.llm_provider,
        llm_model=row.llm_model,
        chunking_strategy=row.chunking_strategy,
        embedding_provider=row.embedding_provider,
        ollama_embedding_model=row.ollama_embedding_model,
        st_embedding_model=row.st_embedding_model,
        reranker_provider=row.reranker_provider,
        rag_reranker_model=row.rag_reranker_model,
    )


async def load_runtime_settings() -> RuntimeRagConfig:
    """Loads the singleton settings row, creating it from the env-based
    Settings defaults on first boot so a fresh deploy behaves exactly as it
    does today until an admin changes something. Called once from
    _bootstrap_infra() before the app starts serving requests."""
    global _current

    async with async_session_factory() as session:
        row = await session.get(RagRuntimeSettings, _SINGLETON_ID)
        if row is None:
            settings = get_settings()
            row = RagRuntimeSettings(
                id=_SINGLETON_ID,
                llm_provider=settings.llm_provider,
                llm_model=settings.llm_model,
                chunking_strategy=settings.chunking_strategy,
                embedding_provider=settings.embedding_provider,
                ollama_embedding_model=settings.ollama_embedding_model,
                st_embedding_model=settings.st_embedding_model,
                reranker_provider=settings.reranker_provider,
                rag_reranker_model=settings.rag_reranker_model,
            )
            session.add(row)
            await session.commit()
            await session.refresh(row)
            logger.info("Seeded rag_runtime_settings from env defaults: %s", row.__dict__)

    _current = _row_to_config(row)
    logger.info("Loaded runtime RAG settings: %s", _current)
    return _current


def get_runtime_settings() -> RuntimeRagConfig:
    if _current is None:
        raise RuntimeError(
            "Runtime RAG settings not loaded - load_runtime_settings() must run during startup "
            "before any provider factory is called."
        )
    return _current


async def get_settings_row() -> RagRuntimeSettings:
    """Fetches the full DB row (including updated_at/updated_by) for the
    admin API - the in-memory RuntimeRagConfig above intentionally only
    carries what the hot-path provider factories need."""
    async with async_session_factory() as session:
        row = await session.get(RagRuntimeSettings, _SINGLETON_ID)
        if row is None:
            raise ServiceError("Runtime RAG settings have not been initialized yet", status_code=500)
        return row


async def update_runtime_settings(updated_by: str, **changes: str | None) -> RagRuntimeSettings:
    """Applies a partial update (None/absent fields are left unchanged),
    validates enum-like fields against their allowed values, persists to the
    DB, and updates the in-memory config every provider factory reads from -
    no separate cache-invalidation step needed, see services/llm/__init__.py
    and friends."""
    global _current

    provided = {key: value for key, value in changes.items() if value is not None}
    for field, value in provided.items():
        allowed = _ALLOWED_VALUES.get(field)
        if allowed is not None and value not in allowed:
            raise ServiceError(
                f"Invalid value for {field}: {value!r} (must be one of {sorted(allowed)})",
                status_code=400,
            )
        if allowed is None and not value.strip():
            raise ServiceError(f"{field} cannot be blank", status_code=400)

    async with async_session_factory() as session:
        row = await session.get(RagRuntimeSettings, _SINGLETON_ID)
        if row is None:
            raise ServiceError("Runtime RAG settings have not been initialized yet", status_code=500)
        for field, value in provided.items():
            setattr(row, field, value)
        row.updated_by = updated_by
        await session.commit()
        await session.refresh(row)

    _current = _row_to_config(row)
    logger.info("Updated runtime RAG settings (by user %s): %s", updated_by, provided)
    if "embedding_provider" in provided:
        logger.warning(
            "embedding_provider changed to %r - existing Weaviate vectors were embedded with a "
            "different model/dimensionality and will not match new queries until documents are "
            "re-ingested. See docs/DECISIONS.md.",
            provided["embedding_provider"],
        )
    return row
