from __future__ import annotations

from app.services.chunking.base import (
    Chunk,
    ChunkingStrategy,
    join_pages_with_offsets,
    page_for_offset,
)
from app.services.pdf_extraction import PageText
from app.services.rag_settings import get_runtime_settings


class CharChunker(ChunkingStrategy):
    """Fixed-size sliding-window chunking by character count, with overlap."""

    async def chunk(self, pages: list[PageText]) -> list[Chunk]:
        settings = get_runtime_settings()
        chunk_size = settings.chunk_size
        overlap = settings.chunk_overlap

        if chunk_size <= 0:
            raise ValueError("chunk_size must be positive")
        if overlap >= chunk_size:
            raise ValueError("overlap must be smaller than chunk_size")

        text, boundaries = join_pages_with_offsets(pages)
        stripped = text.strip()
        if not stripped:
            return []
        # strip() only trims leading whitespace here for offset purposes -
        # leading offset shift keeps page lookups accurate.
        leading_trim = len(text) - len(text.lstrip())

        chunks: list[Chunk] = []
        step = chunk_size - overlap
        for start in range(0, len(stripped), step):
            piece = stripped[start : start + chunk_size]
            if piece:
                chunks.append(
                    Chunk(text=piece, page=page_for_offset(start + leading_trim, boundaries))
                )
            if start + chunk_size >= len(stripped):
                break
        return chunks
