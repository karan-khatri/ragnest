from __future__ import annotations

import logging
import uuid
from datetime import UTC, datetime

from sqlalchemy import select

from app.db.models import Conversation, Message, Workspace, WorkspaceMembership
from app.db.session import async_session_factory
from app.services.documents import delete_document, list_documents_for_workspace
from app.services.workspaces import is_member

logger = logging.getLogger(__name__)


async def create_conversation(user_id: str, workspace_id: str) -> Conversation:
    conversation = Conversation(id=str(uuid.uuid4()), user_id=user_id, workspace_id=workspace_id)
    async with async_session_factory() as session:
        session.add(conversation)
        await session.commit()
        await session.refresh(conversation)
    logger.info(
        "Conversation created: id=%s user_id=%s workspace_id=%s",
        conversation.id,
        user_id,
        workspace_id,
    )
    return conversation


async def get_conversation_for_user(conversation_id: str, user_id: str) -> Conversation | None:
    """The user's own conversation, and only while they belong to its workspace:
    a conversation searches that workspace's documents, so leaving or being
    removed has to end access to it."""
    async with async_session_factory() as session:
        conversation = await session.get(Conversation, conversation_id)
        if (
            conversation is None
            or conversation.user_id != user_id
            or conversation.deleted_at is not None
        ):
            return None
    if not await is_member(conversation.workspace_id, user_id):
        return None
    return conversation


async def list_conversations_for_user(user_id: str) -> list[Conversation]:
    """Same rule as get_conversation_for_user(), for the whole list."""
    async with async_session_factory() as session:
        result = await session.execute(
            select(Conversation)
            .join(
                WorkspaceMembership,
                (WorkspaceMembership.workspace_id == Conversation.workspace_id)
                & (WorkspaceMembership.user_id == Conversation.user_id),
            )
            .join(Workspace, Workspace.id == Conversation.workspace_id)
            .where(
                Conversation.user_id == user_id,
                Conversation.deleted_at.is_(None),
                Workspace.deleted_at.is_(None),
            )
            .order_by(Conversation.updated_at.desc())
        )
        return list(result.scalars().all())


async def list_conversation_ids_for_workspace(workspace_id: str) -> list[str]:
    """Every non-deleted conversation in a workspace, regardless of owner -
    used by delete_workspace()'s cascade, not by any user-facing listing
    (conversations are otherwise strictly private to their creator)."""
    async with async_session_factory() as session:
        result = await session.execute(
            select(Conversation.id).where(
                Conversation.workspace_id == workspace_id, Conversation.deleted_at.is_(None)
            )
        )
        return [row[0] for row in result.all()]


async def add_message(
    conversation_id: str,
    role: str,
    content: str,
    citations: list[dict] | None = None,
    llm_provider: str | None = None,
    llm_model: str | None = None,
) -> Message:
    message = Message(
        id=str(uuid.uuid4()),
        conversation_id=conversation_id,
        role=role,
        content=content,
        citations=citations,
        llm_provider=llm_provider,
        llm_model=llm_model,
    )
    async with async_session_factory() as session:
        session.add(message)
        await session.commit()
        await session.refresh(message)
    logger.info(
        "Message added: id=%s conversation_id=%s role=%s content_length=%d citation_count=%d",
        message.id,
        conversation_id,
        role,
        len(content),
        len(citations) if citations else 0,
    )
    return message


async def get_messages(conversation_id: str) -> list[Message]:
    async with async_session_factory() as session:
        result = await session.execute(
            select(Message)
            .where(Message.conversation_id == conversation_id)
            .order_by(Message.created_at.asc())
        )
        return list(result.scalars().all())


async def update_conversation_model(
    conversation_id: str, llm_provider: str | None, llm_model: str | None
) -> None:
    """Sets which model this conversation's next replies should use - None
    for either field means "use the platform default." Only affects replies
    generated after this call; past assistant Messages keep the
    llm_provider/llm_model they were actually generated with."""
    async with async_session_factory() as session:
        conversation = await session.get(Conversation, conversation_id)
        if conversation is None:
            logger.warning("Model update no-op: no conversation with id=%s", conversation_id)
            return
        conversation.llm_provider = llm_provider
        conversation.llm_model = llm_model
        await session.commit()
    logger.info(
        "Conversation model updated: id=%s llm_provider=%r llm_model=%r",
        conversation_id,
        llm_provider,
        llm_model,
    )


async def update_title(conversation_id: str, title: str) -> None:
    async with async_session_factory() as session:
        conversation = await session.get(Conversation, conversation_id)
        if conversation is None:
            logger.warning("Title update no-op: no conversation with id=%s", conversation_id)
            return
        conversation.title = title
        await session.commit()
    logger.info("Conversation title updated: id=%s", conversation_id)
    logger.debug("Conversation title: id=%s title=%r", conversation_id, title)


async def delete_conversation(conversation_id: str) -> None:
    """Soft-deletes the conversation, then cascades to purge any documents
    scoped privately to it (those are only reachable through the
    conversation, so they'd otherwise be orphaned). Idempotent."""
    async with async_session_factory() as session:
        conversation = await session.get(Conversation, conversation_id)
        if conversation is None or conversation.deleted_at is not None:
            return
        workspace_id = conversation.workspace_id
        conversation.deleted_at = datetime.now(UTC)
        await session.commit()

    scoped_documents = await list_documents_for_workspace(workspace_id, conversation_id=conversation_id)
    for document in scoped_documents:
        await delete_document(document.id)

    logger.info(
        "Conversation deleted: id=%s (cascaded %d conversation-scoped document(s))",
        conversation_id,
        len(scoped_documents),
    )
