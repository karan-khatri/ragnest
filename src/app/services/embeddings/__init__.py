from __future__ import annotations

import asyncio

from app.services.embeddings.base import EmbeddingError, EmbeddingProvider
from app.services.embeddings.ollama import OllamaEmbeddings
from app.services.embeddings.openai_compatible import OpenAICompatibleEmbeddings
from app.services.embeddings.sentence_transformer import SentenceTransformerEmbeddings
from app.services.embeddings.voyage import VoyageEmbeddings
from app.services.rag_settings import get_runtime_settings

__all__ = ["EmbeddingError", "EmbeddingProvider", "get_embeddings"]

# Manual cache keyed by the actual runtime config (not @lru_cache, which
# would never invalidate) - only reconstructs the provider (and reloads the
# model, for sentence_transformers) when an admin has actually changed
# embedding_provider/the relevant model name (or its base_url) via
# /admin/rag-settings or /admin/model-providers.
_cached_key: tuple[str, str, str | None, str | None] | None = None
_cached_instance: EmbeddingProvider | None = None


async def get_embeddings() -> EmbeddingProvider:
    """async so a cache-miss (first call after an admin changes embedding
    settings) can load the model off-thread instead of blocking the event
    loop - SentenceTransformerEmbeddings' constructor can download/load a
    real model from disk, and this used to run synchronously on whichever
    request happened to call it first, stalling every other concurrent
    request for the duration."""
    # Deferred: llm_calls imports app.services.embeddings.base (a submodule
    # of this package), which forces this __init__.py to run first - same
    # circular-import reasoning as get_llm_provider() (services/llm/__init__.py).
    from app.services.llm_calls import LoggingEmbeddingProvider

    global _cached_key, _cached_instance
    settings = get_runtime_settings()
    key = (
        settings.embedding_provider,
        settings.embedding_model,
        settings.embedding_base_url,
        settings.embedding_api_key,
    )

    if key != _cached_key:
        previous_instance = _cached_instance
        if settings.embedding_provider == "ollama":
            raw_instance: EmbeddingProvider = await asyncio.to_thread(
                OllamaEmbeddings, settings.embedding_model, settings.embedding_base_url
            )
        elif settings.embedding_provider == "sentence_transformers":
            raw_instance = await asyncio.to_thread(
                SentenceTransformerEmbeddings, settings.embedding_model
            )
        elif settings.embedding_provider == "voyage":
            raw_instance = await asyncio.to_thread(
                VoyageEmbeddings,
                settings.embedding_model,
                settings.embedding_base_url,
                settings.embedding_api_key,
            )
        elif settings.embedding_base_url:
            raw_instance = await asyncio.to_thread(
                OpenAICompatibleEmbeddings,
                settings.embedding_model,
                settings.embedding_base_url,
                settings.embedding_api_key,
            )
        else:
            raise ValueError(
                f"Unsupported embedding provider: {settings.embedding_provider} (set its host URL to use "
                "it as an OpenAI-compatible API)"
            )
        # Wrapped once here, the only place a provider is ever constructed -
        # every embed() call site (query embedding, multi-query variants,
        # comparison entities, document ingestion, semantic chunking) gets
        # logged to llm_calls for free. See LoggingEmbeddingProvider's own
        # docstring (services/llm_calls.py) for why.
        _cached_instance = LoggingEmbeddingProvider(
            raw_instance, settings.embedding_provider, settings.embedding_model
        )
        _cached_key = key
        if previous_instance is not None:
            # Otherwise OllamaEmbeddings' open httpx.AsyncClient (a
            # connection pool) leaks every time an admin changes the
            # embedding provider/model - garbage collection doesn't reliably
            # close it, and nothing else ever calls close() on the instance
            # being replaced.
            await previous_instance.close()
    assert _cached_instance is not None
    return _cached_instance
