from __future__ import annotations

import asyncio
import logging

from app.db.models import Document
from app.services.chunking import get_chunker
from app.services.chunking.base import Chunk
from app.services.documents import update_status
from app.services.embeddings import EmbeddingError, EmbeddingProvider, get_embeddings
from app.services.pdf_extraction import extract_pages
from app.services.rag_settings import get_runtime_settings
from app.services.vector_store import get_vector_store

logger = logging.getLogger(__name__)

# Chunkers bound chunk size by characters, but the embedding model's context
# limit is in tokens - dense/garbled text (OCR artifacts, non-Latin scripts,
# broken PDF font mappings) can pack far more tokens per character than
# typical English, so a character-bounded chunk can still overflow the
# model's context window.
_MAX_CHUNK_SPLIT_DEPTH = 3
_MIN_SPLITTABLE_CHUNK_LENGTH = 50


async def _embed_chunk(
    embeddings_client: EmbeddingProvider,
    chunk: Chunk,
    document_id: str,
    depth: int = 0,
) -> list[tuple[Chunk, list[float]]]:
    """Embeds one chunk, recursively splitting it in half on a context-
    length overflow rather than losing the whole document to one dense
    chunk. Gives up (dropping just that piece, with a warning) once too
    deep or too small to usefully split further. A split keeps the parent's
    page/section on both halves."""
    try:
        vector = await embeddings_client.embed(chunk.text)
        return [(chunk, vector)]
    except EmbeddingError as exc:
        can_split = depth < _MAX_CHUNK_SPLIT_DEPTH and len(chunk.text) > _MIN_SPLITTABLE_CHUNK_LENGTH
        if can_split and "context length" in str(exc).lower():
            midpoint = len(chunk.text) // 2
            left_chunk = Chunk(text=chunk.text[:midpoint], page=chunk.page, section=chunk.section)
            right_chunk = Chunk(text=chunk.text[midpoint:], page=chunk.page, section=chunk.section)
            left = await _embed_chunk(embeddings_client, left_chunk, document_id, depth + 1)
            right = await _embed_chunk(embeddings_client, right_chunk, document_id, depth + 1)
            return left + right
        logger.warning("Skipping a chunk for document %s that could not be embedded: %s", document_id, exc)
        return []


async def ingest_document(document: Document, pdf_bytes: bytes) -> None:
    """Chunks, embeds, and upserts a PDF's vectors, then marks the document
    "completed" (stamping which IndexConfig/Pipeline were current at the
    time - see documents.update_status()'s docstring). Raises on failure -
    the caller decides how to record that: PDFIngestionWorker._process_record()
    marks the document "failed"; services/reindex.py's rebuild job does the
    same but also isolates the failure to just this one document, not the
    whole batch. Extracted out of PDFIngestionWorker (the only caller until
    now) so Rebuild Index can reuse the exact same ingest path instead of a
    second, drifting implementation."""
    # pypdf's extract_text() is pure-Python and synchronous - for a
    # dense/adversarial PDF (up to the 50MB cap) this can take long enough
    # to stall the whole process's event loop, since the ingestion worker
    # runs in the same process as the FastAPI app (see main.py) - blocking
    # chat/auth/every other tenant's requests for the duration. Thread it
    # like every other blocking call already is (S3, SQS, Weaviate,
    # sentence-transformers).
    pages = await asyncio.to_thread(extract_pages, pdf_bytes)
    chunks = await get_chunker().chunk(pages)
    if not chunks:
        raise ValueError("No extractable text found in PDF")

    embeddings_client = await get_embeddings()
    embedded: list[tuple[Chunk, list[float]]] = []
    for chunk in chunks:
        embedded.extend(await _embed_chunk(embeddings_client, chunk, document.id))

    if not embedded:
        raise ValueError("No chunks could be embedded")

    embedded_texts = [chunk.text for chunk, _ in embedded]
    vectors = [vector for _, vector in embedded]
    embedded_pages = [chunk.page for chunk, _ in embedded]
    embedded_sections = [chunk.section for chunk, _ in embedded]

    await get_vector_store().upsert_chunks(
        document.id,
        document.user_id,
        document.workspace_id,
        document.conversation_id,
        document.original_filename,
        embedded_texts,
        vectors,
        embedded_pages,
        embedded_sections,
    )

    runtime = get_runtime_settings()
    await update_status(
        document.id,
        "completed",
        chunk_count=len(embedded_texts),
        index_config_id=runtime.index_config_id,
        pipeline_id=runtime.pipeline_id,
    )
    logger.info(
        "Completed processing document %s (%d/%d chunks embedded)",
        document.id,
        len(embedded_texts),
        len(chunks),
    )
