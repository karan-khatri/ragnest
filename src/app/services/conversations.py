from __future__ import annotations

import uuid

from sqlalchemy import select

from app.db.models import Conversation, Message
from app.db.session import async_session_factory


async def create_conversation(user_id: str, workspace_id: str) -> Conversation:
    conversation = Conversation(id=str(uuid.uuid4()), user_id=user_id, workspace_id=workspace_id)
    async with async_session_factory() as session:
        session.add(conversation)
        await session.commit()
        await session.refresh(conversation)
    return conversation


async def get_conversation_for_user(conversation_id: str, user_id: str) -> Conversation | None:
    async with async_session_factory() as session:
        conversation = await session.get(Conversation, conversation_id)
        if conversation is None or conversation.user_id != user_id:
            return None
        return conversation


async def list_conversations_for_user(user_id: str) -> list[Conversation]:
    async with async_session_factory() as session:
        result = await session.execute(
            select(Conversation)
            .where(Conversation.user_id == user_id)
            .order_by(Conversation.updated_at.desc())
        )
        return list(result.scalars().all())


async def add_message(conversation_id: str, role: str, content: str) -> Message:
    message = Message(id=str(uuid.uuid4()), conversation_id=conversation_id, role=role, content=content)
    async with async_session_factory() as session:
        session.add(message)
        await session.commit()
        await session.refresh(message)
    return message


async def get_messages(conversation_id: str) -> list[Message]:
    async with async_session_factory() as session:
        result = await session.execute(
            select(Message)
            .where(Message.conversation_id == conversation_id)
            .order_by(Message.created_at.asc())
        )
        return list(result.scalars().all())


async def update_title(conversation_id: str, title: str) -> None:
    async with async_session_factory() as session:
        conversation = await session.get(Conversation, conversation_id)
        if conversation is None:
            return
        conversation.title = title
        await session.commit()
