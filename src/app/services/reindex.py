from __future__ import annotations

import asyncio
import logging
from datetime import UTC, datetime
from typing import TypedDict

from app.core.exceptions import ServiceError
from app.db.models import Document
from app.services.documents import list_reindexable_documents, update_status
from app.services.ingestion import ingest_document
from app.services.storage import get_storage
from app.services.vector_store import get_vector_store

logger = logging.getLogger(__name__)

# Bounded, not unlimited - Weaviate/embedding backends aren't free, and a
# rebuild can touch every document platform-wide.
_MAX_CONCURRENT_REINDEX = 3


class RebuildStatus(TypedDict):
    status: str  # "idle" | "running" | "completed"
    total: int
    processed: int
    failed: int
    started_at: datetime | None
    finished_at: datetime | None


# In-process, in-memory job state - deliberately not a durable queue/table:
# a mid-rebuild process restart is safe to just re-trigger (the collection
# gets wiped and every reindexable document re-ingested from scratch again,
# same as any other run). This does mean the job's progress is lost (and
# must be restarted, not resumed) if the process restarts mid-run - an
# accepted tradeoff for this pass, not an oversight; see docs/DECISIONS.md.
_job: RebuildStatus = {
    "status": "idle",
    "total": 0,
    "processed": 0,
    "failed": 0,
    "started_at": None,
    "finished_at": None,
}


def get_rebuild_status() -> RebuildStatus:
    return dict(_job)  # type: ignore[return-value]


async def start_rebuild_index() -> RebuildStatus:
    if _job["status"] == "running":
        raise ServiceError("A rebuild is already in progress", status_code=409)

    documents = await list_reindexable_documents()
    _job.update(
        status="running", total=len(documents), processed=0, failed=0,
        started_at=datetime.now(UTC), finished_at=None,
    )
    logger.info("Rebuild index started: %d document(s) queued", len(documents))
    # Wipe the whole collection before reprocessing anything, not just each
    # document's own chunks - the embedding provider driving this rebuild
    # may have a different vector dimension than whatever's currently
    # stored (exactly how a mid-flight embedding_provider change previously
    # broke every new upload with a Weaviate dimension-mismatch error, see
    # docs/DECISIONS.md), and a per-document delete-then-reinsert can't fix
    # that as long as any other still-untouched document's old-dimension
    # vectors remain in the same shared collection.
    await get_vector_store().reset_collection()
    asyncio.create_task(_run_rebuild(documents), name="rebuild-index")
    return get_rebuild_status()


async def _reindex_one(document: Document, semaphore: asyncio.Semaphore) -> None:
    async with semaphore:
        try:
            pdf_bytes = await get_storage().get_object_bytes(document.s3_key)
            await update_status(document.id, "processing")
            await ingest_document(document, pdf_bytes)
            _job["processed"] += 1
        except Exception:
            logger.exception("Reindex failed for document %s", document.id)
            await update_status(document.id, "failed", error_message="Reindex failed")
            _job["failed"] += 1


async def _run_rebuild(documents: list[Document]) -> None:
    semaphore = asyncio.Semaphore(_MAX_CONCURRENT_REINDEX)
    await asyncio.gather(*(_reindex_one(document, semaphore) for document in documents))
    _job["status"] = "completed"
    _job["finished_at"] = datetime.now(UTC)
    logger.info(
        "Rebuild index completed: %d processed, %d failed (of %d)",
        _job["processed"],
        _job["failed"],
        _job["total"],
    )
