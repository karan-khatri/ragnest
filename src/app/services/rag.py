from __future__ import annotations

from collections.abc import AsyncIterator

from app.core.config import get_settings
from app.core.logging import get_rag_pipeline_logger
from app.db.models import Message
from app.services.embeddings import get_embeddings
from app.services.llm import LLMProvider, get_llm_provider
from app.services.reranker import get_reranker
from app.services.vector_store import get_vector_store

logger = get_rag_pipeline_logger()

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
    recent_history = history[-_REWRITE_HISTORY_TURNS:]
    messages: list[dict[str, str]] = [{"role": "system", "content": _REWRITE_SYSTEM_PROMPT}]
    messages.extend({"role": message.role, "content": message.content} for message in recent_history)
    messages.append({"role": "user", "content": f"Rewrite this question for search: {query}"})

    logger.info(
        "QUERY REWRITE request: original_query=%r history_turns_included=%d",
        query,
        len(recent_history),
    )
    logger.debug("QUERY REWRITE messages sent to LLM: %r", messages)

    try:
        rewritten = await _collect(get_llm_provider(), messages)
    except Exception as exc:
        logger.warning(
            "QUERY REWRITE failed (%s: %s) - falling back to the original query", type(exc).__name__, exc
        )
        return query

    logger.debug("QUERY REWRITE raw LLM output: %r", rewritten)
    rewritten = rewritten.strip().strip('"')

    if not rewritten:
        logger.warning("QUERY REWRITE returned empty output - falling back to the original query")
        return query

    logger.info("QUERY REWRITE result: %r -> %r", query, rewritten)
    return rewritten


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
    sources: dict[str, list[str]] = {}
    for label, results in (("vector", vector_results), ("bm25", bm25_results)):
        for rank, item in enumerate(results):
            item_id = str(item["id"])
            contribution = 1.0 / (k + rank + 1)
            scores[item_id] = scores.get(item_id, 0.0) + contribution
            items.setdefault(item_id, item)
            sources.setdefault(item_id, []).append(f"{label}#{rank}(+{contribution:.5f})")

    ranked_ids = sorted(scores, key=lambda item_id: scores[item_id], reverse=True)

    logger.info(
        "MERGE (RRF) request: vector_count=%d bm25_count=%d -> merged_count=%d (k=%d)",
        len(vector_results),
        len(bm25_results),
        len(ranked_ids),
        k,
    )
    for rank, item_id in enumerate(ranked_ids):
        logger.debug(
            "MERGE (RRF) result #%d id=%s fused_score=%.6f sources=%s text=%r",
            rank,
            item_id,
            scores[item_id],
            sources[item_id],
            items[item_id].get("text"),
        )

    return [items[item_id] for item_id in ranked_ids]


async def _compress_context(query: str, chunks: list[dict[str, object]]) -> str:
    """Extracts only the query-relevant parts of the final chunks via one
    batched LLM call, to cut noise before it reaches the answering LLM. Falls
    back to the raw concatenated chunks (the pre-compression behavior) if
    compression fails or returns nothing usable."""
    logger.info("CONTEXT COMPRESSION request: query=%r chunk_count=%d", query, len(chunks))

    if not chunks:
        logger.info("CONTEXT COMPRESSION skipped: no chunks")
        return ""

    raw_context = "\n\n".join(
        f"[{chunk.get('filename', 'unknown')}] {chunk.get('text', '')}" for chunk in chunks
    )
    logger.debug("CONTEXT COMPRESSION raw context (pre-compression): %r", raw_context)

    messages = [
        {"role": "system", "content": _COMPRESSION_SYSTEM_PROMPT},
        {"role": "user", "content": f"Question: {query}\n\nExcerpts:\n{raw_context}"},
    ]
    try:
        compressed = await _collect(get_llm_provider(), messages)
    except Exception as exc:
        logger.warning(
            "CONTEXT COMPRESSION failed (%s: %s) - falling back to raw chunks", type(exc).__name__, exc
        )
        return raw_context

    logger.debug("CONTEXT COMPRESSION raw LLM output: %r", compressed)
    compressed = compressed.strip()

    if not compressed:
        logger.warning("CONTEXT COMPRESSION returned empty output - falling back to raw chunks")
        return raw_context

    logger.info(
        "CONTEXT COMPRESSION result: %d chars -> %d chars", len(raw_context), len(compressed)
    )
    return compressed


async def stream_chat_response(
    workspace_id: str, conversation_id: str, query: str, history: list[Message]
) -> AsyncIterator[str]:
    settings = get_settings()

    logger.info(
        "PIPELINE START workspace_id=%s conversation_id=%s query=%r history_length=%d",
        workspace_id,
        conversation_id,
        query,
        len(history),
    )
    logger.debug(
        "PIPELINE START history: %s",
        [{"role": m.role, "content": m.content} for m in history],
    )

    rewritten_query = await _rewrite_query(query, history)

    logger.info("EMBEDDING request: text=%r", rewritten_query)
    query_vector = await get_embeddings().embed(rewritten_query)
    logger.info(
        "EMBEDDING result: dim=%d preview=%s", len(query_vector), query_vector[:5]
    )

    vector_results = await get_vector_store().search(
        workspace_id, conversation_id, query_vector, settings.rag_candidate_pool_size
    )
    bm25_results = await get_vector_store().bm25_search(
        workspace_id, conversation_id, rewritten_query, settings.rag_candidate_pool_size
    )
    merged = _reciprocal_rank_fusion(vector_results, bm25_results)

    reranked = await get_reranker().rerank(rewritten_query, merged)
    top_chunks = reranked[: settings.rag_top_k]
    logger.info(
        "TOP-K SELECTION: keeping %d of %d reranked candidates: %s",
        len(top_chunks),
        len(reranked),
        [chunk.get("id") for chunk in top_chunks],
    )

    # Compression judges relevance against the user's actual question, not the
    # retrieval-only rewritten one.
    context = await _compress_context(query, top_chunks)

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

    logger.info("FINAL GENERATION request: message_count=%d", len(messages))
    logger.debug("FINAL GENERATION messages sent to LLM: %r", messages)

    answer = ""
    async for piece in get_llm_provider().stream_generate(messages):
        answer += piece
        yield piece

    logger.info("FINAL GENERATION result: %d chars", len(answer))
    logger.debug("FINAL GENERATION answer: %r", answer)
    logger.info("PIPELINE END conversation_id=%s", conversation_id)


async def generate_conversation_title(query: str, answer: str) -> str:
    """Called once, after a conversation's first exchange, to replace the
    default placeholder title - see docs/DECISIONS.md."""
    messages = [
        {"role": "system", "content": _TITLE_SYSTEM_PROMPT},
        {"role": "user", "content": f"User: {query}\nAssistant: {answer}"},
    ]
    logger.info("TITLE GENERATION request: query=%r answer_length=%d", query, len(answer))
    title = await _collect(get_llm_provider(), messages)
    logger.debug("TITLE GENERATION raw LLM output: %r", title)
    result = _first_sentence(title)
    logger.info("TITLE GENERATION result: %r", result)
    return result
