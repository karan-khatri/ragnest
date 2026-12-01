from __future__ import annotations

import asyncio
import json
import logging
from collections.abc import AsyncIterator
from dataclasses import dataclass

import httpx
from fastapi import APIRouter, Depends
from fastapi.responses import StreamingResponse

from app.api.deps import get_current_user
from app.core.exceptions import ServiceError
from app.core.responses import success_response
from app.db.models import Message, User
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
from app.services.rag import (
    ChatResult,
    PipelineStage,
    citation_to_dict,
    generate_conversation_title,
    stream_chat_response,
)
from app.services.rag_settings import get_llm_connection, get_runtime_settings, list_model_providers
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

    changes_model = bool({"llm_provider", "llm_model"} & payload.model_fields_set)
    provider, model = payload.llm_provider, payload.llm_model
    # Both null goes back to the platform default. Anything else must name an
    # active registered model - checked before the title is touched.
    if changes_model and (provider is not None or model is not None):
        if provider is None or model is None or await get_llm_connection(provider, model) is None:
            raise ServiceError("That model isn't available. Choose one from the model list.", status_code=400)

    changed = False
    if payload.title is not None:
        await update_title(conversation_id, payload.title)
        changed = True

    if changes_model:
        await update_conversation_model(conversation_id, provider, model)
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
    # separate hardcoded list an admin action silently didn't reach.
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


async def _persist_assistant_reply(
    conversation_id: str,
    user_content: str,
    is_first_exchange: bool,
    collected: str,
    citations: list[dict],
    used_provider: str | None,
    used_model: str | None,
) -> None:
    """Runs once generation ends (success or error) - saves whatever was
    actually generated, then best-effort titles the conversation on its
    first exchange. A title-generation failure must never break the actual
    chat response, which has already been persisted by the time this runs.
    Called from _run_pipeline()'s own finally block, not tied to whether a
    client is still listening - see that function's docstring for why."""
    if not collected:
        return
    await add_message(
        conversation_id, "assistant", collected,
        citations=citations or None, llm_provider=used_provider, llm_model=used_model,
    )
    if not is_first_exchange:
        return
    try:
        title = await generate_conversation_title(user_content, collected)
        if title:
            await update_title(conversation_id, title)
    except Exception:
        logger.exception("Failed to generate title for conversation %s", conversation_id)


@dataclass(frozen=True)
class _PipelineError:
    """Queued when stream_chat_response() raises, so event_stream() can tell
    the client generation actually failed instead of just going quiet. A
    disconnect-safe background task failing silently (e.g. an LLM request
    that times out with zero tokens ever generated) would otherwise look
    identical to a normal, empty-but-successful response on the frontend -
    no error, no answer, nothing - since [DONE] alone doesn't distinguish
    a clean finish from one that gave up."""

    message: str


async def _run_pipeline(
    conversation_id: str,
    workspace_id: str,
    user_content: str,
    history: list[Message],
    llm_provider: str | None,
    llm_model: str | None,
    is_first_exchange: bool,
    queue: asyncio.Queue,
) -> None:
    """Runs stream_chat_response() to completion and persists the result,
    pushing each item onto `queue` as it arrives (None as the end-of-stream
    sentinel) for whichever SSE connection is currently relaying it, if any.

    Scheduled via asyncio.create_task() (see send_message()) specifically so
    this keeps running to completion independent of the HTTP connection: a
    plain `async for ... yield` generator driven directly by StreamingResponse
    gets left suspended (not cleanly cancelled) the moment a client
    disconnects mid-stream - Starlette's stream_response() only stops
    calling the generator forward when the socket write itself raises
    OSError, it doesn't call aclose() on it - so a disconnect could silently
    truncate or entirely lose an in-progress answer. Running the pipeline in
    its own task means a disconnect only stops the relay in event_stream()
    below; generation and persistence continue regardless, so the full
    answer is still there the next time the conversation is opened."""
    collected = ""
    citations: list[dict] = []
    used_provider: str | None = None
    used_model: str | None = None
    try:
        async for chunk in stream_chat_response(
            workspace_id, conversation_id, user_content, history, llm_provider, llm_model
        ):
            if isinstance(chunk, ChatResult):
                citations = [citation_to_dict(citation) for citation in chunk.citations]
                used_provider = chunk.llm_provider
                used_model = chunk.llm_model
            elif isinstance(chunk, str):
                collected += chunk
            queue.put_nowait(chunk)
    except httpx.TimeoutException:
        logger.exception("Failed to generate response for conversation %s (timed out)", conversation_id)
        queue.put_nowait(
            _PipelineError(
                "The model took too long to respond and timed out. This usually means it's genuinely "
                "slow on this hardware (a large model running on CPU) rather than a real error - trying "
                "again, or switching to a smaller model, often helps."
            )
        )
    except Exception:
        logger.exception("Failed to generate response for conversation %s", conversation_id)
        queue.put_nowait(_PipelineError("Something went wrong generating a response. Please try again."))
    finally:
        await _persist_assistant_reply(
            conversation_id, user_content, is_first_exchange, collected, citations, used_provider, used_model
        )
        queue.put_nowait(None)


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
    logger.info("Message received for conversation %s (%d chars)", conversation_id, len(payload.content))
    logger.debug("Message content for conversation %s: %r", conversation_id, payload.content)
    # Raises a 409 with an explanation if no pipeline is configured - before
    # the message is saved, rather than failing inside the background task.
    get_runtime_settings()

    history = await get_messages(conversation_id)
    is_first_exchange = conversation.title is None
    await add_message(conversation_id, "user", payload.content)

    queue: asyncio.Queue = asyncio.Queue()
    asyncio.create_task(
        _run_pipeline(
            conversation.id,
            conversation.workspace_id,
            payload.content,
            history,
            conversation.llm_provider,
            conversation.llm_model,
            is_first_exchange,
            queue,
        ),
        name=f"chat-pipeline-{conversation.id}",
    )

    async def event_stream() -> AsyncIterator[str]:
        # Purely a relay from here down - _run_pipeline() above owns
        # generation and persistence and keeps running even if this loop
        # stops (client disconnect), so nothing here needs its own
        # try/finally around the persistence concern anymore.
        while True:
            chunk = await queue.get()
            if chunk is None:
                break
            if isinstance(chunk, PipelineStage):
                yield f"event: stage\ndata: {json.dumps({'stage': chunk.stage, 'label': chunk.label})}\n\n"
                continue
            if isinstance(chunk, ChatResult):
                citations = [citation_to_dict(citation) for citation in chunk.citations]
                yield f"event: citations\ndata: {json.dumps(citations)}\n\n"
                continue
            if isinstance(chunk, _PipelineError):
                yield f"event: error\ndata: {json.dumps({'message': chunk.message})}\n\n"
                continue
            yield f"data: {json.dumps(chunk)}\n\n"
        yield "data: [DONE]\n\n"

    return StreamingResponse(event_stream(), media_type="text/event-stream")
