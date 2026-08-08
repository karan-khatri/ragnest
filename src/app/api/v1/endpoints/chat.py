from __future__ import annotations

import json
import logging
from collections.abc import AsyncIterator
from dataclasses import asdict

from fastapi import APIRouter, Depends
from fastapi.responses import StreamingResponse

from app.api.deps import get_current_user
from app.core.exceptions import ServiceError
from app.core.responses import success_response
from app.db.models import User
from app.schemas.chat import (
    ConversationDetail,
    ConversationResponse,
    CreateConversationRequest,
    LLMModelOption,
    MessageResponse,
    SendMessageRequest,
    UpdateConversationRequest,
)
from app.schemas.response import APIResponse
from app.services.conversations import (
    add_message,
    create_conversation,
    delete_conversation,
    get_conversation_for_user,
    get_messages,
    list_conversations_for_user,
    update_conversation_model,
    update_title,
)
from app.services.rag import ChatResult, generate_conversation_title, stream_chat_response
from app.services.rag_settings import list_model_providers
from app.services.workspaces import is_member

logger = logging.getLogger(__name__)

router = APIRouter()


@router.post(
    "/conversations",
    response_model=APIResponse[ConversationResponse],
    summary="Create a new conversation in a workspace",
)
async def create_new_conversation(
    payload: CreateConversationRequest, user: User = Depends(get_current_user)
) -> APIResponse[ConversationResponse]:
    if not await is_member(payload.workspace_id, user.id):
        raise ServiceError("Workspace not found", status_code=404)

    conversation = await create_conversation(user.id, payload.workspace_id)
    return success_response(
        data=ConversationResponse.model_validate(conversation), message="Conversation created"
    )


@router.get(
    "/conversations",
    response_model=APIResponse[list[ConversationResponse]],
    summary="List the current user's conversations",
)
async def list_conversations(
    user: User = Depends(get_current_user),
) -> APIResponse[list[ConversationResponse]]:
    conversations = await list_conversations_for_user(user.id)
    return success_response(
        data=[ConversationResponse.model_validate(c) for c in conversations],
        message="Conversations retrieved",
    )


@router.get(
    "/conversations/{conversation_id}",
    response_model=APIResponse[ConversationDetail],
    summary="Get a conversation and its messages",
)
async def get_conversation(
    conversation_id: str, user: User = Depends(get_current_user)
) -> APIResponse[ConversationDetail]:
    conversation = await get_conversation_for_user(conversation_id, user.id)
    if conversation is None:
        raise ServiceError("Conversation not found", status_code=404)

    messages = await get_messages(conversation_id)
    detail = ConversationDetail(
        id=conversation.id,
        workspace_id=conversation.workspace_id,
        title=conversation.title,
        created_at=conversation.created_at,
        updated_at=conversation.updated_at,
        llm_provider=conversation.llm_provider,
        llm_model=conversation.llm_model,
        messages=[MessageResponse.model_validate(message) for message in messages],
    )
    return success_response(data=detail, message="Conversation retrieved")


@router.patch(
    "/conversations/{conversation_id}",
    response_model=APIResponse[ConversationResponse],
    summary="Rename a conversation, or change its model (owner only)",
)
async def patch_conversation(
    conversation_id: str, payload: UpdateConversationRequest, user: User = Depends(get_current_user)
) -> APIResponse[ConversationResponse]:
    conversation = await get_conversation_for_user(conversation_id, user.id)
    if conversation is None:
        raise ServiceError("Conversation not found", status_code=404)

    changed = False
    if payload.title is not None:
        await update_title(conversation_id, payload.title)
        changed = True

    fields_set = payload.model_fields_set
    if "llm_provider" in fields_set or "llm_model" in fields_set:
        await update_conversation_model(conversation_id, payload.llm_provider, payload.llm_model)
        changed = True

    if changed:
        conversation = await get_conversation_for_user(conversation_id, user.id)
        assert conversation is not None

    return success_response(
        data=ConversationResponse.model_validate(conversation), message="Conversation updated"
    )


@router.get(
    "/llm-models",
    response_model=APIResponse[list[LLMModelOption]],
    summary="List the models available for conversations to use",
)
async def list_llm_models(
    user: User = Depends(get_current_user),
) -> APIResponse[list[LLMModelOption]]:
    # Reads the same ModelProvider registry admins manage under
    # /admin/model-providers (kind="llm", active only) - there is exactly
    # one place a model becomes selectable anywhere in the app now, not a
    # separate hardcoded list an admin action silently didn't reach. See
    # docs/DECISIONS.md.
    providers = await list_model_providers(kind="llm")
    return success_response(
        data=[
            LLMModelOption(
                provider=p.provider,
                model=p.model_name,
                label=p.display_name or f"{p.model_name} ({p.provider})",
            )
            for p in providers
        ],
        message="Models retrieved",
    )


@router.delete(
    "/conversations/{conversation_id}",
    response_model=APIResponse[None],
    summary="Delete a conversation (owner only)",
)
async def delete_conversation_endpoint(
    conversation_id: str, user: User = Depends(get_current_user)
) -> APIResponse[None]:
    conversation = await get_conversation_for_user(conversation_id, user.id)
    if conversation is None:
        raise ServiceError("Conversation not found", status_code=404)

    await delete_conversation(conversation_id)
    return success_response(data=None, message="Conversation deleted")


@router.post(
    "/conversations/{conversation_id}/messages",
    summary="Send a message and stream a RAG-generated response (SSE)",
)
async def send_message(
    conversation_id: str,
    payload: SendMessageRequest,
    user: User = Depends(get_current_user),
) -> StreamingResponse:
    conversation = await get_conversation_for_user(conversation_id, user.id)
    if conversation is None:
        raise ServiceError("Conversation not found", status_code=404)

    history = await get_messages(conversation_id)
    is_first_exchange = conversation.title is None
    await add_message(conversation_id, "user", payload.content)

    async def event_stream() -> AsyncIterator[str]:
        collected = ""
        citations: list[dict] = []
        used_provider: str | None = None
        used_model: str | None = None
        try:
            async for chunk in stream_chat_response(
                conversation.workspace_id,
                conversation.id,
                payload.content,
                history,
                conversation.llm_provider,
                conversation.llm_model,
            ):
                if isinstance(chunk, ChatResult):
                    # Always the final item yielded by stream_chat_response().
                    citations = [asdict(citation) for citation in chunk.citations]
                    used_provider = chunk.llm_provider
                    used_model = chunk.llm_model
                    yield f"event: citations\ndata: {json.dumps(citations)}\n\n"
                    continue
                collected += chunk
                yield f"data: {json.dumps(chunk)}\n\n"
        except Exception:
            logger.exception("Failed to generate response for conversation %s", conversation_id)
        finally:
            if collected:
                await add_message(
                    conversation_id,
                    "assistant",
                    collected,
                    citations=citations or None,
                    llm_provider=used_provider,
                    llm_model=used_model,
                )
                if is_first_exchange:
                    # Best-effort: a title-generation failure must never break
                    # the actual chat response.
                    try:
                        title = await generate_conversation_title(payload.content, collected)
                        if title:
                            await update_title(conversation_id, title)
                    except Exception:
                        logger.exception(
                            "Failed to generate title for conversation %s", conversation_id
                        )
            yield "data: [DONE]\n\n"

    return StreamingResponse(event_stream(), media_type="text/event-stream")
