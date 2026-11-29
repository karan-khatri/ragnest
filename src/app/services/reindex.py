"""Rebuild Index: brings every document's stored vectors in line with the active
indexing settings.

The new index is built in a separate collection while the old one keeps serving,
and replaces it only once every document that had vectors has them again. So a
failed or interrupted rebuild loses nothing.

- Standard documents are parsed, chunked and embedded again from the PDF.
- Docling documents keep their chunks: they are never re-parsed or re-chunked.
  Their vectors are copied, or recalculated from the stored text if the
  embedding model changed.
"""

from __future__ import annotations

import asyncio
import logging
import math
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import TypedDict

from app.core.exceptions import ServiceError
from app.db.models import Document
from app.services import index_lock
from app.services.chunking.base import Chunk
from app.services.chunking.structured import embedding_text
from app.services.documents import get_document, list_reindexable_documents, parsed_key_for, update_status
from app.services.embeddings import get_embeddings
from app.services.ingestion import (
    build_parsed_chunks,
    build_standard_chunks,
    embed_chunks,
    mark_indexed,
    store_chunks,
)
from app.services.storage import ObjectMissingError, get_storage
from app.services.vector_store import get_vector_store

logger = logging.getLogger(__name__)

# Bounded, not unlimited - Weaviate/embedding backends aren't free, and a
# rebuild can touch every document platform-wide.
_MAX_CONCURRENT_REINDEX = 3
# A stored vector this close to a freshly computed one came from the same model.
_SAME_MODEL_SIMILARITY = 0.999

_NOTHING_TO_REBUILD_FROM = (
    "Its search index and uploaded file are both missing - delete this document and upload it again"
)


class RebuildStatus(TypedDict):
    status: str  # "idle" | "running" | "completed" | "failed"
    total: int
    processed: int
    failed: int
    message: str | None  # why the rebuild failed
    started_at: datetime | None
    finished_at: datetime | None


@dataclass(frozen=True)
class _Outcome:
    document_id: str
    # "indexed": in the new collection. "unusable": has nothing to carry over,
    # so it doesn't hold the rebuild back. "error": had vectors that could not
    # be rebuilt - the old index must stay.
    kind: str
    chunk_count: int = 0
    error: str | None = None


# In-process, in-memory job state - deliberately not a durable queue/table: a
# restart mid-rebuild leaves the old index in use, and running it again starts
# over. Progress is lost with the process, an accepted tradeoff.
_job: RebuildStatus = {
    "status": "idle",
    "total": 0,
    "processed": 0,
    "failed": 0,
    "message": None,
    "started_at": None,
    "finished_at": None,
}


# The running job, held so it isn't garbage-collected midway.
_task: asyncio.Task[None] | None = None


def get_rebuild_status() -> RebuildStatus:
    return dict(_job)  # type: ignore[return-value]


async def start_rebuild_index() -> RebuildStatus:
    if _job["status"] == "running":
        raise ServiceError("A rebuild is already in progress", status_code=409)

    # Claimed before the first await, so two requests can't both start one.
    _job.update(
        status="running", total=0, processed=0, failed=0, message=None,
        started_at=datetime.now(UTC), finished_at=None,
    )
    try:
        _job["total"] = len(await list_reindexable_documents())
    except Exception:
        _job["status"] = "idle"
        raise
    logger.info("Rebuild index started: %d document(s) queued", _job["total"])
    global _task
    _task = asyncio.create_task(_run_rebuild(), name="rebuild-index")
    return get_rebuild_status()


async def _run_rebuild() -> None:
    try:
        async with index_lock.rebuilding():
            await _rebuild()
    except Exception as exc:
        logger.exception("Rebuild index failed")
        _finish("failed", f"{exc} - the previous index was kept")


async def _rebuild() -> None:
    # Listed under the lock: nothing else is being ingested from here on.
    documents = await list_reindexable_documents()
    _job["total"] = len(documents)
    store = get_vector_store()
    target = await store.create_rebuild_collection()
    try:
        semaphore = asyncio.Semaphore(_MAX_CONCURRENT_REINDEX)
        outcomes = await asyncio.gather(
            *(_rebuild_one(document, target, semaphore) for document in documents)
        )
        errors = [outcome for outcome in outcomes if outcome.kind == "error"]
        if errors:
            await store.discard_collection(target)
            _finish(
                "failed",
                f"{len(errors)} document(s) could not be rebuilt, so the previous index was kept. "
                f"First error: {errors[0].error}",
            )
            return
        # A document deleted while the rebuild ran must not come back.
        for outcome in outcomes:
            current = await get_document(outcome.document_id)
            if current is None or current.deleted_at is not None:
                await store.delete_chunks_for_document(outcome.document_id)
        await store.activate_collection(target)
    except Exception:
        await store.discard_collection(target)
        raise

    # Statuses change only now that the new index is the one in use.
    for outcome in outcomes:
        if outcome.kind == "indexed":
            await mark_indexed(outcome.document_id, outcome.chunk_count)
        else:
            await update_status(outcome.document_id, "failed", error_message=outcome.error)
    _finish("completed", None)


def _finish(status: str, message: str | None) -> None:
    _job.update(status=status, message=message, finished_at=datetime.now(UTC))
    logger.info(
        "Rebuild index %s: %d processed, %d failed (of %d) %s",
        status,
        _job["processed"],
        _job["failed"],
        _job["total"],
        message or "",
    )


async def _rebuild_one(document: Document, target: str, semaphore: asyncio.Semaphore) -> _Outcome:
    async with semaphore:
        stored: list[dict[str, object]] = []
        try:
            stored = await get_vector_store().fetch_all_chunks(
                document.id, include_vector=document.parser == "docling"
            )
            if document.parser == "docling":
                embedded = await _carry_over_docling(document, stored)
            else:
                embedded = await _rebuild_standard(document, stored)
            await store_chunks(document, embedded, collection_name=target)
        except Exception as exc:
            logger.exception("Reindex failed for document %s", document.id)
            _job["failed"] += 1
            # Without stored vectors there is nothing a switch could lose.
            kind = "error" if stored else "unusable"
            reason = _NOTHING_TO_REBUILD_FROM if isinstance(exc, ObjectMissingError) else str(exc)
            return _Outcome(document.id, kind, error=f"{document.original_filename}: {reason}")
        _job["processed"] += 1
        return _Outcome(document.id, "indexed", chunk_count=len(embedded))


async def _rebuild_standard(
    document: Document, stored: list[dict[str, object]]
) -> list[tuple[Chunk, list[float]]]:
    try:
        pdf_bytes = await get_storage().get_object_bytes(document.s3_key)
    except ObjectMissingError:
        if not stored:
            raise
        logger.warning(
            "PDF of document %s is gone - re-embedding its stored chunks without re-chunking", document.id
        )
        return await embed_chunks(document.id, [_stored_chunk(item) for item in stored], strict=True)
    chunks = await build_standard_chunks(pdf_bytes)
    # Strict when replacing a working index: no chunk may quietly drop out.
    return await embed_chunks(document.id, chunks, strict=bool(stored))


async def _carry_over_docling(
    document: Document, stored: list[dict[str, object]]
) -> list[tuple[Chunk, list[float]]]:
    if not stored:
        # Nothing indexed to keep: build it from the uploaded parse output.
        storage = get_storage()
        parsed_bytes = await storage.get_object_bytes(parsed_key_for(document.id))
        pdf_bytes = await storage.get_object_bytes(document.s3_key)
        return await embed_chunks(document.id, await build_parsed_chunks(pdf_bytes, parsed_bytes))

    chunks = [_stored_chunk(item, structured=True) for item in stored]
    if await _same_embedding_model(chunks[0], stored[0]["vector"]):  # type: ignore[arg-type]
        return [(chunk, item["vector"]) for chunk, item in zip(chunks, stored, strict=True)]  # type: ignore[misc]
    return await embed_chunks(document.id, chunks, strict=True)


async def _same_embedding_model(chunk: Chunk, stored_vector: list[float]) -> bool:
    """Embeds one chunk and compares it with what is stored for it. Asking the
    model itself is reliable where its name isn't: a provider's model can be
    edited in place."""
    embeddings = await get_embeddings()
    fresh = (await embeddings.embed_documents([chunk.embed_text or chunk.text]))[0]
    if len(fresh) != len(stored_vector):
        return False
    norms = math.hypot(*fresh) * math.hypot(*stored_vector)
    if norms == 0:
        return False
    dot = sum(a * b for a, b in zip(fresh, stored_vector, strict=True))
    return dot / norms >= _SAME_MODEL_SIMILARITY


def _stored_chunk(item: dict[str, object], structured: bool = False) -> Chunk:
    text = str(item["text"])
    section = item.get("section")
    section = str(section) if section else None
    label = item.get("page_label")
    parent = item.get("parent_key")
    return Chunk(
        text=text,
        page=int(item["page"]),  # type: ignore[call-overload]
        section=section,
        embed_text=embedding_text(text, section) if structured and section else None,
        page_label=str(label) if label else None,
        parent_key=str(parent) if parent else None,
    )
