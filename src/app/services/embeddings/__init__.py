from __future__ import annotations

import asyncio

from app.services.embeddings.base import EmbeddingError, EmbeddingProvider
from app.services.embeddings.ollama import OllamaEmbeddings
from app.services.embeddings.sentence_transformer import SentenceTransformerEmbeddings
from app.services.rag_settings import get_runtime_settings

__all__ = ["EmbeddingError", "EmbeddingProvider", "get_embeddings"]

# Manual cache keyed by the actual runtime config (not @lru_cache, which
# would never invalidate) - only reconstructs the provider (and reloads the
# model, for sentence_transformers) when an admin has actually changed
# embedding_provider/the relevant model name (or its base_url) via
# /admin/rag-settings or /admin/model-providers.
_cached_key: tuple[str, str, str | None] | None = None
_cached_instance: EmbeddingProvider | None = None


async def get_embeddings() -> EmbeddingProvider:
    """async so a cache-miss (first call after an admin changes embedding
    settings) can load the model off-thread instead of blocking the event
    loop - SentenceTransformerEmbeddings' constructor can download/load a
    real model from disk, and this used to run synchronously on whichever
    request happened to call it first, stalling every other concurrent
    request for the duration."""
    global _cached_key, _cached_instance
    settings = get_runtime_settings()
    key = (settings.embedding_provider, settings.embedding_model, settings.embedding_base_url)

    if key != _cached_key:
        previous_instance = _cached_instance
        if settings.embedding_provider == "ollama":
            _cached_instance = await asyncio.to_thread(
                OllamaEmbeddings, settings.embedding_model, settings.embedding_base_url
            )
        elif settings.embedding_provider == "sentence_transformers":
            _cached_instance = await asyncio.to_thread(
                SentenceTransformerEmbeddings, settings.embedding_model
            )
        else:
            raise ValueError(f"Unsupported embedding provider: {settings.embedding_provider}")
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
