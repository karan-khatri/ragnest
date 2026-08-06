from __future__ import annotations

import re
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from difflib import SequenceMatcher
from enum import StrEnum
from itertools import zip_longest

from app.core.config import Settings
from app.core.logging import get_rag_pipeline_logger
from app.services.embeddings import get_embeddings
from app.services.vector_store import get_vector_store

logger = get_rag_pipeline_logger()

_RRF_K = 60
_NARROW_TOP_K = 3
_BM25_FAVORED_WEIGHTS = (1.0, 1.5)
_SUMMARY_TOP_K_MULTIPLIER = 3
_SUMMARY_TOP_K_CAP = 15
_SUMMARY_BUCKET_COUNT = 5
_PROCEDURE_TOP_K_MULTIPLIER = 2
_DEDUPE_SIMILARITY_THRESHOLD = 0.85

_YEAR_PATTERN = re.compile(r"\b(19|20)\d{2}\b")
_DIGIT_PATTERN = re.compile(r"\d")


class Intent(StrEnum):
    GENERAL = "general"
    COMPARISON = "comparison"
    SUMMARY = "summary"
    DEFINITION = "definition"
    LIST = "list"
    TIMELINE = "timeline"
    SPECIFIC_FACT = "specific_fact"
    CALCULATION = "calculation"
    TRANSLATION = "translation"
    PROCEDURE = "procedure"


@dataclass(frozen=True)
class RetrievalContext:
    workspace_id: str
    conversation_id: str | None
    query_vector: list[float]
    rewritten_query: str
    entities: list[str]
    settings: Settings


def _reciprocal_rank_fusion(
    vector_results: list[dict[str, object]],
    bm25_results: list[dict[str, object]],
    k: int = _RRF_K,
    weights: tuple[float, float] = (1.0, 1.0),
) -> list[dict[str, object]]:
    """Merges and de-dupes two ranked result lists by their Weaviate object id.
    Uses rank (not raw score) so vector cosine-similarity and BM25 score -
    which live on incomparable scales - never need to be normalized against
    each other. `weights` (vector, bm25) lets a strategy bias fusion toward
    one source without a separate code path."""
    vector_weight, bm25_weight = weights
    scores: dict[str, float] = {}
    items: dict[str, dict[str, object]] = {}
    sources: dict[str, list[str]] = {}
    for label, results, weight in (
        ("vector", vector_results, vector_weight),
        ("bm25", bm25_results, bm25_weight),
    ):
        for rank, item in enumerate(results):
            item_id = str(item["id"])
            contribution = weight / (k + rank + 1)
            scores[item_id] = scores.get(item_id, 0.0) + contribution
            items.setdefault(item_id, item)
            sources.setdefault(item_id, []).append(f"{label}#{rank}(+{contribution:.5f})")

    ranked_ids = sorted(scores, key=lambda item_id: scores[item_id], reverse=True)

    logger.info(
        "MERGE (RRF) request: vector_count=%d bm25_count=%d -> merged_count=%d (k=%d, weights=%s)",
        len(vector_results),
        len(bm25_results),
        len(ranked_ids),
        k,
        weights,
    )
    for rank, item_id in enumerate(ranked_ids):
        # Attached for downstream use (NoOpReranker's citation-score fallback)
        # - previously computed for sorting only, then silently discarded.
        items[item_id]["rrf_score"] = scores[item_id]
        logger.debug(
            "MERGE (RRF) result #%d id=%s fused_score=%.6f sources=%s text=%r",
            rank,
            item_id,
            scores[item_id],
            sources[item_id],
            items[item_id].get("text"),
        )

    return [items[item_id] for item_id in ranked_ids]


async def _dense_and_bm25(
    ctx: RetrievalContext, query_vector: list[float], query_text: str, pool_size: int
) -> tuple[list[dict[str, object]], list[dict[str, object]]]:
    store = get_vector_store()
    vector_results = await store.search(ctx.workspace_id, ctx.conversation_id, query_vector, pool_size)
    bm25_results = await store.bm25_search(ctx.workspace_id, ctx.conversation_id, query_text, pool_size)
    return vector_results, bm25_results


def _has_numeric_content(text: str) -> bool:
    return bool(_DIGIT_PATTERN.search(text))


def _extract_year(text: str) -> int | None:
    match = _YEAR_PATTERN.search(text)
    return int(match.group()) if match else None


def _dedupe_near_identical(
    chunks: list[dict[str, object]], threshold: float = _DEDUPE_SIMILARITY_THRESHOLD
) -> list[dict[str, object]]:
    """Drops chunks whose text is near-identical to one already kept, so a
    "list the X" answer doesn't waste its top_k on redundant near-duplicates
    of the same item."""
    kept: list[dict[str, object]] = []
    for chunk in chunks:
        text = str(chunk.get("text", ""))
        if any(
            SequenceMatcher(None, text, str(existing.get("text", ""))).ratio() >= threshold
            for existing in kept
        ):
            continue
        kept.append(chunk)
    return kept


# --- retrieval (pre-rerank) ---


async def _retrieve_general(ctx: RetrievalContext) -> list[dict[str, object]]:
    vector_results, bm25_results = await _dense_and_bm25(
        ctx, ctx.query_vector, ctx.rewritten_query, ctx.settings.rag_candidate_pool_size
    )
    return _reciprocal_rank_fusion(vector_results, bm25_results)


async def _retrieve_definition(ctx: RetrievalContext) -> list[dict[str, object]]:
    # Definitions are conceptual, not keyword-exact - dense-only.
    store = get_vector_store()
    vector_results = await store.search(
        ctx.workspace_id, ctx.conversation_id, ctx.query_vector, ctx.settings.rag_candidate_pool_size
    )
    return _reciprocal_rank_fusion(vector_results, [])


async def _retrieve_specific_fact(ctx: RetrievalContext) -> list[dict[str, object]]:
    # Exact terms matter more than semantic similarity - favor BM25.
    vector_results, bm25_results = await _dense_and_bm25(
        ctx, ctx.query_vector, ctx.rewritten_query, ctx.settings.rag_candidate_pool_size
    )
    return _reciprocal_rank_fusion(vector_results, bm25_results, weights=_BM25_FAVORED_WEIGHTS)


async def _retrieve_calculation(ctx: RetrievalContext) -> list[dict[str, object]]:
    # Numbers are exact tokens BM25 handles well - favor BM25, then also
    # surface numeric-content chunks first among the merged results.
    vector_results, bm25_results = await _dense_and_bm25(
        ctx, ctx.query_vector, ctx.rewritten_query, ctx.settings.rag_candidate_pool_size
    )
    merged = _reciprocal_rank_fusion(vector_results, bm25_results, weights=_BM25_FAVORED_WEIGHTS)
    numeric = [item for item in merged if _has_numeric_content(str(item.get("text", "")))]
    non_numeric = [item for item in merged if not _has_numeric_content(str(item.get("text", "")))]
    return numeric + non_numeric


async def _retrieve_summary(ctx: RetrievalContext) -> list[dict[str, object]]:
    # Wider net than usual - summary needs broad coverage, not narrow precision.
    pool_size = ctx.settings.rag_candidate_pool_size * 2
    vector_results, bm25_results = await _dense_and_bm25(
        ctx, ctx.query_vector, ctx.rewritten_query, pool_size
    )
    return _reciprocal_rank_fusion(vector_results, bm25_results)


async def _retrieve_comparison(ctx: RetrievalContext) -> list[dict[str, object]]:
    if len(ctx.entities) < 2:
        logger.info(
            "COMPARISON retrieval: fewer than 2 entities classified (%s) - falling back to general",
            ctx.entities,
        )
        return await _retrieve_general(ctx)

    embeddings = await get_embeddings()
    pool_size = ctx.settings.rag_candidate_pool_size
    per_entity_ranked: list[list[dict[str, object]]] = []
    for entity in ctx.entities:
        entity_query = f"{ctx.rewritten_query} {entity}"
        entity_vector = await embeddings.embed(entity_query)
        vector_results, bm25_results = await _dense_and_bm25(ctx, entity_vector, entity_query, pool_size)
        per_entity_ranked.append(_reciprocal_rank_fusion(vector_results, bm25_results))

    # Round-robin interleave so no single entity's results dominate the
    # eventual top_k just by having a stronger overall match.
    interleaved: list[dict[str, object]] = []
    seen_ids: set[str] = set()
    for row in zip_longest(*per_entity_ranked):
        for item in row:
            if item is None:
                continue
            item_id = str(item["id"])
            if item_id in seen_ids:
                continue
            seen_ids.add(item_id)
            interleaved.append(item)
    return interleaved


async def _retrieve_procedure(ctx: RetrievalContext) -> list[dict[str, object]]:
    return await _retrieve_general(ctx)


# --- postprocessing (post-rerank) ---


async def _postprocess_default(
    reranked: list[dict[str, object]], ctx: RetrievalContext
) -> list[dict[str, object]]:
    return reranked[: ctx.settings.rag_top_k]


async def _postprocess_narrow(
    reranked: list[dict[str, object]], ctx: RetrievalContext
) -> list[dict[str, object]]:
    return reranked[:_NARROW_TOP_K]


async def _postprocess_list(
    reranked: list[dict[str, object]], ctx: RetrievalContext
) -> list[dict[str, object]]:
    deduped = _dedupe_near_identical(reranked)
    return deduped[: ctx.settings.rag_top_k]


async def _postprocess_timeline(
    reranked: list[dict[str, object]], ctx: RetrievalContext
) -> list[dict[str, object]]:
    top = reranked[: ctx.settings.rag_top_k]
    with_year = sorted(
        (item for item in top if _extract_year(str(item.get("text", ""))) is not None),
        key=lambda item: _extract_year(str(item.get("text", ""))) or 0,
    )
    without_year = [item for item in top if _extract_year(str(item.get("text", ""))) is None]
    return with_year + without_year


async def _postprocess_summary(
    reranked: list[dict[str, object]], ctx: RetrievalContext
) -> list[dict[str, object]]:
    target = min(ctx.settings.rag_top_k * _SUMMARY_TOP_K_MULTIPLIER, _SUMMARY_TOP_K_CAP)
    candidates = reranked[:target]

    by_doc: dict[str, list[dict[str, object]]] = {}
    for item in candidates:
        by_doc.setdefault(str(item.get("document_id")), []).append(item)

    # Bucket each document's candidates by chunk_index range and keep only
    # the best-reranked (first-seen, since `candidates` is already ranked)
    # chunk per bucket, so the summary spreads across the document instead
    # of clustering around whichever passage was most similar to the query.
    selected: list[dict[str, object]] = []
    for doc_items in by_doc.values():
        max_index = max(int(item.get("chunk_index", 0)) for item in doc_items)
        bucket_size = max(1, (max_index // _SUMMARY_BUCKET_COUNT) + 1)
        buckets: dict[int, dict[str, object]] = {}
        for item in doc_items:
            bucket = int(item.get("chunk_index", 0)) // bucket_size
            buckets.setdefault(bucket, item)
        selected.extend(buckets.values())

    return selected[:target]


async def _postprocess_procedure(
    reranked: list[dict[str, object]], ctx: RetrievalContext
) -> list[dict[str, object]]:
    anchors = reranked[: ctx.settings.rag_top_k]
    store = get_vector_store()
    by_id: dict[str, dict[str, object]] = {str(item["id"]): item for item in anchors}

    for anchor in anchors:
        document_id = anchor.get("document_id")
        chunk_index = anchor.get("chunk_index")
        if document_id is None or chunk_index is None:
            continue
        neighbors = await store.fetch_chunks_by_document(
            str(document_id), [int(chunk_index) - 1, int(chunk_index) + 1]
        )
        for neighbor in neighbors:
            by_id.setdefault(str(neighbor["id"]), neighbor)

    cap = ctx.settings.rag_top_k * _PROCEDURE_TOP_K_MULTIPLIER
    # Original document order, not relevance order - a procedure reads as a
    # sequence of steps, not as a ranked list of matches.
    ordered = sorted(
        by_id.values(),
        key=lambda item: (str(item.get("document_id")), int(item.get("chunk_index", 0))),
    )
    return ordered[:cap]


@dataclass(frozen=True)
class Strategy:
    retrieve: Callable[[RetrievalContext], Awaitable[list[dict[str, object]]]]
    postprocess: Callable[
        [list[dict[str, object]], RetrievalContext], Awaitable[list[dict[str, object]]]
    ]


# Translation is intentionally absent - it skips retrieval entirely and never
# reaches this dispatch table, see stream_chat_response() in rag.py.
_STRATEGIES: dict[Intent, Strategy] = {
    Intent.GENERAL: Strategy(_retrieve_general, _postprocess_default),
    Intent.DEFINITION: Strategy(_retrieve_definition, _postprocess_narrow),
    Intent.SPECIFIC_FACT: Strategy(_retrieve_specific_fact, _postprocess_narrow),
    Intent.CALCULATION: Strategy(_retrieve_calculation, _postprocess_default),
    Intent.LIST: Strategy(_retrieve_general, _postprocess_list),
    Intent.SUMMARY: Strategy(_retrieve_summary, _postprocess_summary),
    Intent.TIMELINE: Strategy(_retrieve_general, _postprocess_timeline),
    Intent.COMPARISON: Strategy(_retrieve_comparison, _postprocess_default),
    Intent.PROCEDURE: Strategy(_retrieve_procedure, _postprocess_procedure),
}


def get_strategy(intent: Intent) -> Strategy:
    return _STRATEGIES.get(intent, _STRATEGIES[Intent.GENERAL])
