from __future__ import annotations

import logging
import uuid
from datetime import datetime, timezone

from sqlalchemy import select

from app.db.models import Document
from app.db.session import async_session_factory
from app.services.storage import get_storage
from app.services.vector_store import get_vector_store
from app.services.workspaces import is_member

logger = logging.getLogger(__name__)


async def create_document(
    original_filename: str,
    user_id: str,
    workspace_id: str,
    conversation_id: str | None = None,
) -> Document:
    document_id = str(uuid.uuid4())
    document = Document(
        id=document_id,
        user_id=user_id,
        workspace_id=workspace_id,
        conversation_id=conversation_id,
        s3_key=f"uploads/{document_id}/{original_filename}",
        original_filename=original_filename,
        status="pending",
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
    upload-ownership-based - see docs/DECISIONS.md."""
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


async def update_status(
    document_id: str,
    status: str,
    error_message: str | None = None,
    chunk_count: int | None = None,
) -> None:
    async with async_session_factory() as session:
        document = await session.get(Document, document_id)
        if document is None:
            logger.warning("Status update no-op: no document with id=%s", document_id)
            return
        document.status = status
        if error_message is not None:
            document.error_message = error_message
        if chunk_count is not None:
            document.chunk_count = chunk_count
        await session.commit()
    logger.info(
        "Document status updated: id=%s status=%s chunk_count=%s error_message=%r",
        document_id,
        status,
        chunk_count,
        error_message,
    )


async def delete_document(document_id: str) -> None:
    """Soft-deletes the Document row (recoverable at the DB level, e.g. for
    a future admin trash view) but immediately, permanently purges the
    underlying S3 object and Weaviate vectors - there's no undelete-with-
    storage-restore flow. Idempotent - a no-op if already deleted."""
    document = await get_document(document_id)
    if document is None or document.deleted_at is not None:
        return

    async with async_session_factory() as session:
        row = await session.get(Document, document_id)
        if row is None or row.deleted_at is not None:
            return
        row.deleted_at = datetime.now(timezone.utc)
        await session.commit()

    await get_storage().delete_object(document.s3_key)
    await get_vector_store().delete_chunks_for_document(document_id)
    logger.info(
        "Document deleted: id=%s filename=%r workspace_id=%s",
        document_id,
        document.original_filename,
        document.workspace_id,
    )


def document_id_from_key(s3_key: str) -> str:
    return s3_key.split("/")[1]
