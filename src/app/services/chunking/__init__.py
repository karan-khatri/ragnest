from __future__ import annotations

from app.services.chunking.base import ChunkingStrategy
from app.services.chunking.char import CharChunker
from app.services.chunking.semantic import SemanticChunker
from app.services.rag_settings import get_runtime_settings

__all__ = ["ChunkingStrategy", "get_chunker"]

# Manual cache keyed by the actual runtime config, not @lru_cache - an
# @lru_cache'd factory would keep serving the instance built at process
# startup forever, silently ignoring any admin change to chunking_strategy.
_cached_key: str | None = None
_cached_instance: ChunkingStrategy | None = None


def get_chunker() -> ChunkingStrategy:
    global _cached_key, _cached_instance
    settings = get_runtime_settings()
    if settings.chunking_strategy != _cached_key:
        if settings.chunking_strategy == "char":
            _cached_instance = CharChunker()
        elif settings.chunking_strategy == "semantic":
            _cached_instance = SemanticChunker()
        else:
            raise ValueError(f"Unsupported chunking strategy: {settings.chunking_strategy}")
        _cached_key = settings.chunking_strategy
    assert _cached_instance is not None
    return _cached_instance
