from __future__ import annotations

from app.core.config import get_settings
from app.services.chunking.base import ChunkingStrategy


class CharChunker(ChunkingStrategy):
    """Fixed-size sliding-window chunking by character count, with overlap."""

    async def chunk(self, text: str) -> list[str]:
        settings = get_settings()
        chunk_size = settings.chunk_size
        overlap = settings.chunk_overlap

        if chunk_size <= 0:
            raise ValueError("chunk_size must be positive")
        if overlap >= chunk_size:
            raise ValueError("overlap must be smaller than chunk_size")

        stripped = text.strip()
        if not stripped:
            return []

        chunks: list[str] = []
        step = chunk_size - overlap
        for start in range(0, len(stripped), step):
            piece = stripped[start : start + chunk_size]
            if piece:
                chunks.append(piece)
            if start + chunk_size >= len(stripped):
                break
        return chunks
