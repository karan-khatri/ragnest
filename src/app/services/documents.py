from __future__ import annotations

import logging
import re
import uuid
from datetime import UTC, datetime

from sqlalchemy import select

from app.db.models import Document
from app.db.session import async_session_factory
from app.services.rag_settings import get_runtime_settings
from app.services.storage import get_storage
from app.services.vector_store import get_vector_store
from app.services.workspaces import is_member

logger = logging.getLogger(__name__)

_MAX_FILENAME_LENGTH = 255

# A Docling document can receive its parsed JSON straight after the PDF
# ("pending" - the upload dialog sends both), while it waits for it, or again
# after a failed attempt (e.g. a corrupt zip) - never mid-processing.
PARSED_UPLOAD_ALLOWED_STATUSES = ("pending", "awaiting_parse", "failed")
_UNSAFE_FILENAME_CHARS = re.compile(r"[\x00-\x1f\x7f\\/]")


def _sanitize_filename(raw: str) -> str:
    """The client-supplied file name flows, unsanitized, into an S3 key
    (document identity comes from the UUID prefix, so this can't traverse
    within the bucket - S3 has no real directory hierarchy) and into every
    API response/log line that mentions this document. Strips path
    separators and control characters (log-injection, header-injection if
    ever echoed into a Content-Disposition header) and caps length (S3 keys
    cap at 1024 bytes total). Falls back to a generic name if nothing
    printable survives, rather than storing an empty string."""
    cleaned = _UNSAFE_FILENAME_CHARS.sub("_", raw).strip().lstrip(".")
    cleaned = cleaned[:_MAX_FILENAME_LENGTH]
    return cleaned or "upload.pdf"


async def create_document(
    original_filename: str,
    user_id: str,
    workspace_id: str,
    conversation_id: str | None = None,
    parser: str = "pymupdf",
) -> Document:
    original_filename = _sanitize_filename(original_filename)
    document_id = str(uuid.uuid4())
    # Stamps which IndexConfig/Pipeline are active right now - the config
    # that will actually process this upload. ingest_document() re-stamps
    # both once processing completes (which matters for Rebuild Index,
    # where the active config may have changed since the original upload -
    # see services/reindex.py), but a NOT NULL index_config_id has to be set
    # from the moment the row exists, not just once ingestion finishes.
    runtime = get_runtime_settings()
    document = Document(
        id=document_id,
        user_id=user_id,
        workspace_id=workspace_id,
        conversation_id=conversation_id,
        s3_key=f"uploads/{document_id}/{original_filename}",
        original_filename=original_filename,
        status="pending",
        parser=parser,
        index_config_id=runtime.index_config_id,
        pipeline_id=runtime.pipeline_id,
    )
    async with async_session_factory() as session:
        session.add(document)
        await session.commit()
        await session.refresh(document)
    logger.info(
        "Document created: id=%s filename=%r user_id=%s workspace_id=%s conversation_id=%s",
        document_id,
        original_filename,
        user_id,
        workspace_id,
        conversation_id,
    )
    return document


async def get_document(document_id: str) -> Document | None:
    """Raw fetch by id, deleted or not - used internally (pdf_worker,
    delete_document() itself). User-facing lookups should use
    get_document_for_workspace_member() instead."""
    async with async_session_factory() as session:
        return await session.get(Document, document_id)


async def get_document_for_workspace_member(document_id: str, user_id: str) -> Document | None:
    """Documents are workspace-shared, so access is membership-based, not
    upload-ownership-based."""
    document = await get_document(document_id)
    if (
        document is None
        or document.deleted_at is not None
        or not await is_member(document.workspace_id, user_id)
    ):
        return None
    return document


async def list_documents_for_workspace(
    workspace_id: str, conversation_id: str | None = None
) -> list[Document]:
    """conversation_id=None lists only workspace-shared docs; passing an id
    lists that conversation's private docs instead. Excludes deleted documents."""
    async with async_session_factory() as session:
        result = await session.execute(
            select(Document)
            .where(
                Document.workspace_id == workspace_id,
                Document.conversation_id == conversation_id,
                Document.deleted_at.is_(None),
            )
            .order_by(Document.created_at.desc())
        )
        return list(result.scalars().all())


async def list_all_documents_for_workspace(workspace_id: str) -> list[Document]:
    """Every non-deleted document in a workspace, shared or conversation-scoped
    - used by delete_workspace()'s cascade, not by any user-facing listing."""
    async with async_session_factory() as session:
        result = await session.execute(
            select(Document).where(
                Document.workspace_id == workspace_id, Document.deleted_at.is_(None)
            )
        )
        return list(result.scalars().all())


async def parsed_upload_pending(document: Document) -> bool:
    """Whether a Docling document's parsed ZIP is in storage and still to be
    processed. The status alone can't say: it changes only once the worker gets
    to the upload, which can be long after it arrived."""
    if document.parser != "docling" or document.status not in PARSED_UPLOAD_ALLOWED_STATUSES:
        return False
    try:
        received = await get_storage().object_modified_at(parsed_key_for(document.id))
    except Exception:
        # Not worth failing a document listing over.
        logger.warning("Could not check for the parsed ZIP of %s", document.id, exc_info=True)
        return False
    if received is None:
        return False
    if document.status != "failed":
        return True
    # After a failure, only a ZIP uploaded since then is waiting.
    failed_at = document.updated_at
    if failed_at.tzinfo is None:
        failed_at = failed_at.replace(tzinfo=UTC)
    return received > failed_at


async def update_status(
    document_id: str,
    status: str,
    error_message: str | None = None,
    chunk_count: int | None = None,
    index_config_id: str | None = None,
    pipeline_id: str | None = None,
) -> None:
    """index_config_id/pipeline_id are only ever passed on a "completed"
    transition (services/ingestion.py) - they stamp exactly which IndexConfig/
    Pipeline produced this document's current vectors, so a later embedding/
    chunking settings change can be traced back to "which documents still
    need reindexing." See db/models.py's Document/IndexConfig docstrings."""
    async with async_session_factory() as session:
        document = await session.get(Document, document_id)
        if document is None:
            logger.warning("Status update no-op: no document with id=%s", document_id)
            return
        document.status = status
        if error_message is not None:
            document.error_message = error_message
        elif status in ("processing", "completed"):
            # A retry that gets this far has left the earlier failure behind.
            document.error_message = None
        if chunk_count is not None:
            document.chunk_count = chunk_count
        if index_config_id is not None:
            document.index_config_id = index_config_id
        if pipeline_id is not None:
            document.pipeline_id = pipeline_id
        await session.commit()
    logger.info(
        "Document status updated: id=%s status=%s chunk_count=%s error_message=%r",
        document_id,
        status,
        chunk_count,
        error_message,
    )


async def list_reindexable_documents() -> list[Document]:
    """Every non-deleted, fully-uploaded document platform-wide (not scoped
    to one workspace, unlike everything else in this file) - the input set
    for services/reindex.py's Rebuild Index job. "pending"/"processing"
    documents are excluded: they're already mid-ingest (or about to be) via
    the normal upload path, not stalled ones a rebuild needs to rescue."""
    async with async_session_factory() as session:
        result = await session.execute(
            select(Document).where(
                Document.status.in_(("completed", "failed")),
                Document.deleted_at.is_(None),
            )
        )
        return list(result.scalars().all())


async def purge_document_data(document: Document) -> None:
    """Removes a document's files and search chunks. Safe to repeat."""
    await get_storage().delete_object(document.s3_key)
    # Docling documents also keep their uploaded parse output; a no-op for the rest.
    await get_storage().delete_object(parsed_key_for(document.id))
    await get_vector_store().delete_chunks_for_document(document.id)


async def discard_if_deleted(document_id: str) -> bool:
    """For indexing: whether the document has been deleted, after removing
    anything stored for it since."""
    document = await get_document(document_id)
    if document is None or document.deleted_at is None:
        return False
    await purge_document_data(document)
    logger.info("Discarded data stored for deleted document %s", document_id)
    return True


async def delete_document(document_id: str) -> None:
    """Purges the underlying S3 object and Weaviate vectors first, and only
    soft-deletes the Document row (recoverable at the DB level, e.g. for a
    future admin trash view) once both purges succeed - not the other order.
    S3/Weaviate aren't transactional with Postgres, so a mid-operation
    failure is inevitable eventually; purging first means a failure leaves
    the document still visible and un-deleted, and simply retrying the same
    call finishes the job (both purges are no-ops against an already-gone
    object/already-empty vector set). Marking the row deleted first, as this
    used to, had the opposite failure mode: delete_document() early-returns
    for anything already soft-deleted, so a purge failure after a successful
    soft-delete could never be retried - it permanently orphaned the S3
    object and Weaviate vectors with no way back in. Idempotent either way
    if nothing fails."""
    document = await get_document(document_id)
    if document is None or document.deleted_at is not None:
        return

    await purge_document_data(document)

    async with async_session_factory() as session:
        row = await session.get(Document, document_id)
        if row is None or row.deleted_at is not None:
            return
        row.deleted_at = datetime.now(UTC)
        await session.commit()

    # Indexing may have stored chunks after the purge above and looked for the
    # mark before it was set. It looks after storing (discard_if_deleted()), so
    # removing them once more here covers every ordering of the two.
    await get_vector_store().delete_chunks_for_document(document_id)

    logger.info(
        "Document deleted: id=%s filename=%r workspace_id=%s",
        document_id,
        document.original_filename,
        document.workspace_id,
    )


def document_id_from_key(s3_key: str) -> str:
    return s3_key.split("/")[1]


def parsed_key_for(document_id: str) -> str:
    return f"parsed/{document_id}/parts.zip"
