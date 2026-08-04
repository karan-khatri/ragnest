from __future__ import annotations

import logging
from collections.abc import AsyncIterator

from app.core.config import get_settings
from app.db.models import Message
from app.services.embeddings import get_embeddings
from app.services.llm import LLMProvider, get_llm_provider
from app.services.reranker import get_reranker
from app.services.vector_store import get_vector_store

logger = logging.getLogger(__name__)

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

_REWRITE_SYSTEM_PROMPT = (
    "You rewrite a user's latest question into a standalone search query for a "
    "document retrieval system. Resolve pronouns and references using the "
    "conversation history if needed. Respond with only the rewritten query - "
    "no quotes, no explanation, no preamble."
)

_COMPRESSION_SYSTEM_PROMPT = (
    "You are given several labeled document excerpts and a user's question. For "
    "each excerpt, extract only the sentences relevant to the question, verbatim "
    "- do not paraphrase, summarize, or add anything not in the original text. "
    "Keep each excerpt's [filename] label before its kept sentences. Omit "
    "excerpts with nothing relevant entirely."
)

_REWRITE_HISTORY_TURNS = 4
_RRF_K = 60


async def _collect(provider: LLMProvider, messages: list[dict[str, str]]) -> str:
    """Collects a full stream_generate() response into a single string - used
    for the pipeline's non-streaming LLM calls (rewrite, compression, title)."""
    text = ""
    async for piece in provider.stream_generate(messages):
        text += piece
    return text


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


async def _rewrite_query(query: str, history: list[Message]) -> str:
    """Rewrites the query into a standalone search query, using recent history
    so follow-ups ("what about its pricing?") resolve correctly instead of
    embedding poorly in isolation. Never blocks retrieval: falls back to the
    original query on any failure or empty output."""
    messages: list[dict[str, str]] = [{"role": "system", "content": _REWRITE_SYSTEM_PROMPT}]
    messages.extend(
        {"role": message.role, "content": message.content}
        for message in history[-_REWRITE_HISTORY_TURNS:]
    )
    messages.append({"role": "user", "content": f"Rewrite this question for search: {query}"})

    try:
        rewritten = await _collect(get_llm_provider(), messages)
    except Exception:
        logger.exception("Query rewrite failed, falling back to the original query")
        return query

    rewritten = rewritten.strip().strip('"')
    return rewritten or query


def _reciprocal_rank_fusion(
    vector_results: list[dict[str, object]],
    bm25_results: list[dict[str, object]],
    k: int = _RRF_K,
) -> list[dict[str, object]]:
    """Merges and de-dupes two ranked result lists by their Weaviate object id.
    Uses rank (not raw score) so vector cosine-similarity and BM25 score -
    which live on incomparable scales - never need to be normalized against
    each other."""
    scores: dict[str, float] = {}
    items: dict[str, dict[str, object]] = {}
    for results in (vector_results, bm25_results):
        for rank, item in enumerate(results):
            item_id = str(item["id"])
            scores[item_id] = scores.get(item_id, 0.0) + 1.0 / (k + rank + 1)
            items.setdefault(item_id, item)

    ranked_ids = sorted(scores, key=lambda item_id: scores[item_id], reverse=True)
    return [items[item_id] for item_id in ranked_ids]


async def _compress_context(query: str, chunks: list[dict[str, object]]) -> str:
    """Extracts only the query-relevant parts of the final chunks via one
    batched LLM call, to cut noise before it reaches the answering LLM. Falls
    back to the raw concatenated chunks (the pre-compression behavior) if
    compression fails or returns nothing usable."""
    if not chunks:
        return ""

    raw_context = "\n\n".join(
        f"[{chunk.get('filename', 'unknown')}] {chunk.get('text', '')}" for chunk in chunks
    )

    messages = [
        {"role": "system", "content": _COMPRESSION_SYSTEM_PROMPT},
        {"role": "user", "content": f"Question: {query}\n\nExcerpts:\n{raw_context}"},
    ]
    try:
        compressed = await _collect(get_llm_provider(), messages)
    except Exception:
        logger.exception("Context compression failed, falling back to raw chunks")
        return raw_context

    compressed = compressed.strip()
    return compressed if compressed else raw_context


async def stream_chat_response(
    workspace_id: str, conversation_id: str, query: str, history: list[Message]
) -> AsyncIterator[str]:
    settings = get_settings()

    rewritten_query = await _rewrite_query(query, history)
    logger.info("Rewrote query %r -> %r", query, rewritten_query)

    query_vector = await get_embeddings().embed(rewritten_query)
    vector_results = await get_vector_store().search(
        workspace_id, conversation_id, query_vector, settings.rag_candidate_pool_size
    )
    bm25_results = await get_vector_store().bm25_search(
        workspace_id, conversation_id, rewritten_query, settings.rag_candidate_pool_size
    )
    merged = _reciprocal_rank_fusion(vector_results, bm25_results)
    logger.info(
        "Retrieved %d vector + %d BM25 candidates -> %d merged",
        len(vector_results),
        len(bm25_results),
        len(merged),
    )

    reranked = await get_reranker().rerank(rewritten_query, merged)
    top_chunks = reranked[: settings.rag_top_k]

    # Compression judges relevance against the user's actual question, not the
    # retrieval-only rewritten one.
    context = await _compress_context(query, top_chunks)
    logger.info("Compressed context to %d characters from %d chunks", len(context), len(top_chunks))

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
    title = await _collect(get_llm_provider(), messages)
    return _first_sentence(title)
