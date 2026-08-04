from __future__ import annotations

from functools import lru_cache

from app.core.config import get_settings
from app.services.embeddings.base import EmbeddingError, EmbeddingProvider
from app.services.embeddings.ollama import OllamaEmbeddings
from app.services.embeddings.sentence_transformer import SentenceTransformerEmbeddings

__all__ = ["EmbeddingError", "EmbeddingProvider", "get_embeddings"]


@lru_cache
def get_embeddings() -> EmbeddingProvider:
    settings = get_settings()
    if settings.embedding_provider == "ollama":
        return OllamaEmbeddings()
    if settings.embedding_provider == "sentence_transformers":
        return SentenceTransformerEmbeddings()
    raise ValueError(f"Unsupported embedding provider: {settings.embedding_provider}")
