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
