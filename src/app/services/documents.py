from __future__ import annotations

import logging
import uuid

from sqlalchemy import select

from app.db.models import Document
from app.db.session import async_session_factory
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
    async with async_session_factory() as session:
        return await session.get(Document, document_id)


async def get_document_for_workspace_member(document_id: str, user_id: str) -> Document | None:
    """Documents are workspace-shared, so access is membership-based, not
    upload-ownership-based - see docs/DECISIONS.md."""
    document = await get_document(document_id)
    if document is None or not await is_member(document.workspace_id, user_id):
        return None
    return document


async def list_documents_for_workspace(
    workspace_id: str, conversation_id: str | None = None
) -> list[Document]:
    """conversation_id=None lists only workspace-shared docs; passing an id
    lists that conversation's private docs instead."""
    async with async_session_factory() as session:
        result = await session.execute(
            select(Document)
            .where(
                Document.workspace_id == workspace_id,
                Document.conversation_id == conversation_id,
            )
            .order_by(Document.created_at.desc())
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


def document_id_from_key(s3_key: str) -> str:
    return s3_key.split("/")[1]
