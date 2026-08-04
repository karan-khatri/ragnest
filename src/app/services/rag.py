from __future__ import annotations

from collections.abc import AsyncIterator

from app.core.config import get_settings
from app.db.models import Message
from app.services.embeddings import get_embeddings
from app.services.llm import get_llm_provider
from app.services.vector_store import get_vector_store

_SYSTEM_PROMPT_TEMPLATE = (
    "You are a helpful assistant answering questions using the user's own documents. "
    "Use the retrieved context below if it's relevant; if it doesn't contain the answer, "
    "say so rather than guessing.\n\nContext:\n{context}"
)

_TITLE_SYSTEM_PROMPT = (
    "Summarize the exchange below as a conversation title. Respond with exactly one "
    "short sentence and nothing else - no quotes, no preamble, no multiple sentences."
)
_TITLE_MAX_LENGTH = 120


def _first_sentence(text: str, max_length: int = _TITLE_MAX_LENGTH) -> str:
    """Best-effort enforcement of "one sentence" in case the LLM ignores the
    instruction - truncates at the first sentence terminator, then falls back
    to a hard character cap."""
    cleaned = text.strip().strip('"').strip()
    for terminator in (". ", "! ", "? "):
        index = cleaned.find(terminator)
        if index != -1:
            cleaned = cleaned[: index + 1]
            break
    if len(cleaned) > max_length:
        cleaned = cleaned[: max_length - 1].rstrip() + "…"
    return cleaned


async def stream_chat_response(
    workspace_id: str, conversation_id: str, query: str, history: list[Message]
) -> AsyncIterator[str]:
    settings = get_settings()

    query_vector = await get_embeddings().embed(query)
    chunks = await get_vector_store().search(
        workspace_id, conversation_id, query_vector, settings.rag_top_k
    )
    context = "\n\n".join(
        f"[{chunk.get('filename', 'unknown')}] {chunk.get('text', '')}" for chunk in chunks
    )

    messages: list[dict[str, str]] = [
        {
            "role": "system",
            "content": _SYSTEM_PROMPT_TEMPLATE.format(
                context=context or "No relevant documents found."
            ),
        }
    ]
    messages.extend({"role": message.role, "content": message.content} for message in history)
    messages.append({"role": "user", "content": query})

    async for piece in get_llm_provider().stream_generate(messages):
        yield piece


async def generate_conversation_title(query: str, answer: str) -> str:
    """Called once, after a conversation's first exchange, to replace the
    default placeholder title - see docs/DECISIONS.md."""
    messages = [
        {"role": "system", "content": _TITLE_SYSTEM_PROMPT},
        {"role": "user", "content": f"User: {query}\nAssistant: {answer}"},
    ]
    title = ""
    async for piece in get_llm_provider().stream_generate(messages):
        title += piece
    return _first_sentence(title)
