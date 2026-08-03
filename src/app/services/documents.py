from __future__ import annotations

import uuid

from app.db.models import Document
from app.db.session import async_session_factory


async def create_document(original_filename: str, user_id: str) -> Document:
    document_id = str(uuid.uuid4())
    document = Document(
        id=document_id,
        user_id=user_id,
        s3_key=f"uploads/{document_id}/{original_filename}",
        original_filename=original_filename,
        status="pending",
    )
    async with async_session_factory() as session:
        session.add(document)
        await session.commit()
        await session.refresh(document)
    return document


async def get_document(document_id: str) -> Document | None:
    async with async_session_factory() as session:
        return await session.get(Document, document_id)


async def get_document_for_user(document_id: str, user_id: str) -> Document | None:
    document = await get_document(document_id)
    if document is None or document.user_id != user_id:
        return None
    return document


async def update_status(
    document_id: str,
    status: str,
    error_message: str | None = None,
    chunk_count: int | None = None,
) -> None:
    async with async_session_factory() as session:
        document = await session.get(Document, document_id)
        if document is None:
            return
        document.status = status
        if error_message is not None:
            document.error_message = error_message
        if chunk_count is not None:
            document.chunk_count = chunk_count
        await session.commit()


def document_id_from_key(s3_key: str) -> str:
    return s3_key.split("/")[1]
