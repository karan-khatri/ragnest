from __future__ import annotations

import asyncio
import logging
from dataclasses import replace

from app.db.models import Document
from app.services.chunking import get_chunker
from app.services.chunking.base import Chunk
from app.services.chunking.structured import build_structured_chunks
from app.services.documents import discard_if_deleted, update_status
from app.services.embeddings import EmbeddingError, EmbeddingProvider, get_embeddings
from app.services.parsing.docling_elements import build_elements, load_docling_parts, read_outline
from app.services.pdf_extraction import extract_pages, page_labels
from app.services.rag_settings import get_runtime_settings
from app.services.vector_store import get_vector_store

logger = logging.getLogger(__name__)

# Chunkers bound chunk size by characters, but the embedding model's context
# limit is in tokens - dense/garbled text (OCR artifacts, non-Latin scripts,
# broken PDF font mappings) can pack far more tokens per character than
# typical English, so a character-bounded chunk can still overflow the
# model's context window.
_MAX_CHUNK_SPLIT_DEPTH = 3
# How many chunks go to the embedder per call (API providers split further by
# their own token budget).
_EMBED_BATCH_SIZE = 64
_MIN_SPLITTABLE_CHUNK_LENGTH = 50


async def _embed_chunk(
    embeddings_client: EmbeddingProvider,
    chunk: Chunk,
    document_id: str,
    depth: int = 0,
    strict: bool = False,
) -> list[tuple[Chunk, list[float]]]:
    """Embeds one chunk, recursively splitting it in half on a context-
    length overflow rather than losing the whole document to one dense
    chunk. Gives up (dropping just that piece, with a warning) once too
    deep or too small to usefully split further - or raises, if strict. A
    split keeps the parent's page/section on both halves."""
    try:
        vector = await embeddings_client.embed(chunk.embed_text or chunk.text)
        return [(chunk, vector)]
    except EmbeddingError as exc:
        can_split = depth < _MAX_CHUNK_SPLIT_DEPTH and len(chunk.text) > _MIN_SPLITTABLE_CHUNK_LENGTH
        if can_split and "context length" in str(exc).lower():
            midpoint = len(chunk.text) // 2
            # Halves are cut from the stored text and embed it as is: the
            # section prefix of embed_text is not worth duplicating on both.
            left_chunk = replace(chunk, text=chunk.text[:midpoint], embed_text=None)
            right_chunk = replace(chunk, text=chunk.text[midpoint:], embed_text=None)
            left = await _embed_chunk(embeddings_client, left_chunk, document_id, depth + 1, strict)
            right = await _embed_chunk(embeddings_client, right_chunk, document_id, depth + 1, strict)
            return left + right
        if strict:
            raise
        logger.warning("Skipping a chunk for document %s that could not be embedded: %s", document_id, exc)
        return []


async def build_standard_chunks(pdf_bytes: bytes) -> list[Chunk]:
    """A standard PDF's text layer, chunked with the current indexing settings."""
    # PDF text extraction is synchronous CPU work - for a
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
    return await _with_page_labels(chunks, pdf_bytes)


async def build_parsed_chunks(pdf_bytes: bytes, parsed_bytes: bytes) -> list[Chunk]:
    """Chunks of a document parsed offline with Docling: the uploaded Docling
    JSON (zip of parts) gives structure, the PDF itself supplies the bookmark
    outline and the text layer that listings are checked against."""

    def _build() -> list[Chunk]:
        parts = load_docling_parts(parsed_bytes)
        outline, start_page = read_outline(pdf_bytes)
        return build_structured_chunks(build_elements(parts, outline, start_page))

    chunks = await asyncio.to_thread(_build)
    if not chunks:
        raise ValueError("No chunks could be built from the parsed document")
    return await _with_page_labels(chunks, pdf_bytes)


async def _with_page_labels(chunks: list[Chunk], pdf_bytes: bytes) -> list[Chunk]:
    labels = await asyncio.to_thread(page_labels, pdf_bytes)
    return [replace(chunk, page_label=labels.get(chunk.page)) for chunk in chunks]


async def ingest_document(document: Document, pdf_bytes: bytes) -> None:
    """Chunks, embeds, and stores a PDF's vectors, then marks the document
    "completed" (stamping which IndexConfig/Pipeline were current at the
    time - see documents.update_status()'s docstring). Raises on failure -
    the caller decides how to record that. Rebuild Index (services/reindex.py)
    uses the same building blocks, so the two paths can't drift apart."""
    await _embed_and_store(document, await build_standard_chunks(pdf_bytes))


async def ingest_parsed_document(document: Document, pdf_bytes: bytes, parsed_bytes: bytes) -> None:
    """Ingest path for Docling documents; everything after chunking is shared
    with ingest_document()."""
    await _embed_and_store(document, await build_parsed_chunks(pdf_bytes, parsed_bytes))


async def embed_chunks(
    document_id: str, chunks: list[Chunk], strict: bool = False
) -> list[tuple[Chunk, list[float]]]:
    """Pairs each chunk with its vector. A chunk the model can't take is left
    out with a warning, unless strict, which raises instead."""
    embeddings_client = await get_embeddings()
    embedded: list[tuple[Chunk, list[float]]] = []
    for start in range(0, len(chunks), _EMBED_BATCH_SIZE):
        group = chunks[start : start + _EMBED_BATCH_SIZE]
        try:
            group_vectors = await embeddings_client.embed_documents(
                [chunk.embed_text or chunk.text for chunk in group]
            )
            embedded.extend(zip(group, group_vectors, strict=True))
        except EmbeddingError:
            # One bad chunk shouldn't lose the group: redo it chunk by chunk
            # through the recursive splitter below.
            for chunk in group:
                embedded.extend(await _embed_chunk(embeddings_client, chunk, document_id, strict=strict))

    if not embedded:
        raise ValueError("No chunks could be embedded")
    return embedded


async def store_chunks(
    document: Document,
    embedded: list[tuple[Chunk, list[float]]],
    collection_name: str | None = None,
) -> None:
    # Only a rebuild writes anywhere but the collection in use.
    target = {} if collection_name is None else {"collection_name": collection_name}
    await get_vector_store().upsert_chunks(
        document.id,
        document.user_id,
        document.workspace_id,
        document.conversation_id,
        document.original_filename,
        [chunk.text for chunk, _ in embedded],
        [vector for _, vector in embedded],
        [chunk.page for chunk, _ in embedded],
        [chunk.section for chunk, _ in embedded],
        page_labels=[chunk.page_label for chunk, _ in embedded],
        parent_keys=[chunk.parent_key for chunk, _ in embedded],
        **target,
    )


async def mark_indexed(document_id: str, chunk_count: int) -> None:
    runtime = get_runtime_settings()
    await update_status(
        document_id,
        "completed",
        chunk_count=chunk_count,
        index_config_id=runtime.index_config_id,
        pipeline_id=runtime.pipeline_id,
    )


async def _embed_and_store(document: Document, chunks: list[Chunk]) -> None:
    embedded = await embed_chunks(document.id, chunks)
    # Replace, never add to, what is already stored: the same upload event can
    # arrive twice. Done only once the new vectors exist.
    try:
        await get_vector_store().delete_chunks_for_document(document.id)
        await store_chunks(document, embedded)
    finally:
        # The document can be deleted while it is being indexed. Looked for
        # after storing (even a partly failed store), never only before.
        deleted = await discard_if_deleted(document.id)
    if deleted:
        return
    await mark_indexed(document.id, len(embedded))
    logger.info(
        "Completed processing document %s (%d/%d chunks embedded)",
        document.id,
        len(embedded),
        len(chunks),
    )
