from __future__ import annotations

from functools import lru_cache

from app.core.config import get_settings
from app.services.chunking.base import ChunkingStrategy
from app.services.chunking.char import CharChunker
from app.services.chunking.semantic import SemanticChunker

__all__ = ["ChunkingStrategy", "get_chunker"]


@lru_cache
def get_chunker() -> ChunkingStrategy:
    settings = get_settings()
    if settings.chunking_strategy == "char":
        return CharChunker()
    if settings.chunking_strategy == "semantic":
        return SemanticChunker()
    raise ValueError(f"Unsupported chunking strategy: {settings.chunking_strategy}")
