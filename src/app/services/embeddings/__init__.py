from __future__ import annotations

from app.services.embeddings.base import EmbeddingError, EmbeddingProvider
from app.services.embeddings.ollama import OllamaEmbeddings
from app.services.embeddings.sentence_transformer import SentenceTransformerEmbeddings
from app.services.rag_settings import get_runtime_settings

__all__ = ["EmbeddingError", "EmbeddingProvider", "get_embeddings"]

# Manual cache keyed by the actual runtime config (not @lru_cache, which
# would never invalidate) - only reconstructs the provider (and reloads the
# model, for sentence_transformers) when an admin has actually changed
# embedding_provider/the relevant model name via /admin/rag-settings.
_cached_key: tuple[str, str] | None = None
_cached_instance: EmbeddingProvider | None = None


def get_embeddings() -> EmbeddingProvider:
    global _cached_key, _cached_instance
    settings = get_runtime_settings()
    if settings.embedding_provider == "ollama":
        key = (settings.embedding_provider, settings.ollama_embedding_model)
    elif settings.embedding_provider == "sentence_transformers":
        key = (settings.embedding_provider, settings.st_embedding_model)
    else:
        raise ValueError(f"Unsupported embedding provider: {settings.embedding_provider}")

    if key != _cached_key:
        if settings.embedding_provider == "ollama":
            _cached_instance = OllamaEmbeddings(settings.ollama_embedding_model)
        else:
            _cached_instance = SentenceTransformerEmbeddings(settings.st_embedding_model)
        _cached_key = key
    assert _cached_instance is not None
    return _cached_instance
