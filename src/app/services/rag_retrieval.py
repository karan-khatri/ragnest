from __future__ import annotations

import re
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from difflib import SequenceMatcher
from enum import StrEnum
from itertools import zip_longest

from app.core.logging import get_rag_pipeline_logger, redact_secrets
from app.services.embeddings import get_embeddings
from app.services.llm import collect_response, get_llm_provider
from app.services.rag_settings import RuntimeRagConfig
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

_MULTI_QUERY_SYSTEM_PROMPT_TEMPLATE = (
    "Given a user's search query, write {count} alternative phrasings that capture the same "
    "information need using different words or sentence structure. Respond with exactly {count} "
    "lines, one phrasing per line, no numbering, no commentary."
)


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
    runtime: RuntimeRagConfig


def _fuse_ranked_lists(
    sources: list[tuple[str, list[dict[str, object]], float]], k: int = _RRF_K
) -> list[dict[str, object]]:
    """Merges and de-dupes N ranked result lists (each a (label, results,
    weight) tuple) by their Weaviate object id, via Reciprocal Rank Fusion.
    Uses rank (not raw score) so lists on incomparable scales (vector
    cosine-similarity, BM25 score, or N differently-worded query variants'
    own vector results) never need to be normalized against each other.
    Generalizes what used to be a fixed 2-source function - needed for
    multi-query fan-out (N vector-search result lists) on top of the
    original vector+BM25 fusion, which is now just the N=2 case via
    _reciprocal_rank_fusion() below."""
    scores: dict[str, float] = {}
    items: dict[str, dict[str, object]] = {}
    sources_log: dict[str, list[str]] = {}
    for label, results, weight in sources:
        for rank, item in enumerate(results):
            item_id = str(item["id"])
            contribution = weight / (k + rank + 1)
            scores[item_id] = scores.get(item_id, 0.0) + contribution
            items.setdefault(item_id, item)
            sources_log.setdefault(item_id, []).append(f"{label}#{rank}(+{contribution:.5f})")

    ranked_ids = sorted(scores, key=lambda item_id: scores[item_id], reverse=True)

    logger.info(
        "MERGE (RRF) request: sources=%s -> merged_count=%d (k=%d)",
        [(label, len(results)) for label, results, _ in sources],
        len(ranked_ids),
        k,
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
            sources_log[item_id],
            items[item_id].get("text"),
        )

    return [items[item_id] for item_id in ranked_ids]


def _reciprocal_rank_fusion(
    vector_results: list[dict[str, object]],
    bm25_results: list[dict[str, object]],
    k: int = _RRF_K,
    weights: tuple[float, float] = (1.0, 1.0),
) -> list[dict[str, object]]:
    """The original 2-source (vector, bm25) fusion - now a thin wrapper
    around the generalized _fuse_ranked_lists(). `weights` (vector, bm25)
    lets a strategy bias fusion toward one source without a separate code
    path."""
    vector_weight, bm25_weight = weights
    return _fuse_ranked_lists([("vector", vector_results, vector_weight), ("bm25", bm25_results, bm25_weight)], k)


def _resolve_fusion(
    ctx: RetrievalContext,
    vector_results: list[dict[str, object]],
    bm25_results: list[dict[str, object]],
    default_weights: tuple[float, float] = (1.0, 1.0),
) -> list[dict[str, object]]:
    """Applies runtime.search_type's manual override ("dense"/"bm25"/
    "hybrid"), or falls through to the caller's own per-intent
    default_weights when search_type is "auto" (the default - today's exact
    behavior, unchanged). Every _retrieve_* strategy calls this instead of
    _reciprocal_rank_fusion() directly, so a manual override applies
    uniformly across every intent rather than needing a special case per
    strategy."""
    search_type = ctx.runtime.search_type
    if search_type == "dense":
        return _reciprocal_rank_fusion(vector_results, [], weights=(1.0, 0.0))
    if search_type == "bm25":
        return _reciprocal_rank_fusion([], bm25_results, weights=(0.0, 1.0))
    if search_type == "hybrid":
        alpha = ctx.runtime.hybrid_alpha
        return _reciprocal_rank_fusion(vector_results, bm25_results, weights=(alpha, 1 - alpha))
    return _reciprocal_rank_fusion(vector_results, bm25_results, weights=default_weights)


def _filter_by_similarity(
    vector_results: list[dict[str, object]], threshold: float
) -> list[dict[str, object]]:
    """Drops vector-search results below a minimum cosine similarity.
    threshold<=0 is a no-op (the default - disabled). Weaviate's default
    distance metric (Configure.Vectors.self_provided(), no metric override -
    see vector_store.py's ensure_schema()) is cosine, so 1 - distance is a
    valid similarity here; not applied to BM25 results, which are on an
    incomparable score scale - same reasoning the RRF fusion above already
    uses rank over raw score for."""
    if threshold <= 0.0:
        return vector_results
    return [result for result in vector_results if (1 - float(result.get("distance", 1.0))) >= threshold]


async def _maybe_generate_query_variants(ctx: RetrievalContext, query_text: str) -> list[str]:
    """Returns [query_text] alone when multi-query retrieval is disabled or
    the configured count is too small to matter; otherwise
    [query_text, variant_1, ...] via one extra LLM call asking for
    alternate phrasings. Fails open (falls back to [query_text]) on any
    error or unparseable/empty output - same pattern
    _classify_and_rewrite()/_compress_context() (services/rag.py) use for
    their own LLM calls."""
    if not ctx.runtime.enable_multi_query or ctx.runtime.multi_query_count < 2:
        return [query_text]

    count = ctx.runtime.multi_query_count - 1
    messages = [
        {"role": "system", "content": _MULTI_QUERY_SYSTEM_PROMPT_TEMPLATE.format(count=count)},
        {"role": "user", "content": query_text},
    ]
    try:
        raw = await collect_response(
            get_llm_provider(),
            messages,
            temperature=ctx.runtime.llm_temperature,
            top_p=ctx.runtime.llm_top_p,
            max_tokens=ctx.runtime.llm_max_tokens,
        )
    except Exception as exc:
        logger.warning(
            "MULTI-QUERY generation failed (%s: %s) - using the original query only",
            type(exc).__name__,
            redact_secrets(str(exc)),
        )
        return [query_text]

    variants = [line.strip() for line in raw.splitlines() if line.strip()]
    if not variants:
        logger.warning("MULTI-QUERY generation returned no usable variants - using the original query only")
        return [query_text]

    logger.info("MULTI-QUERY generated %d variant(s)", len(variants))
    logger.debug("MULTI-QUERY variants for %r: %s", query_text, variants)
    return [query_text, *variants[:count]]


async def _multi_query_vector_search(
    ctx: RetrievalContext,
    base_vector: list[float],
    query_text: str,
    pool_size: int,
    *,
    multi_query: bool,
) -> list[dict[str, object]]:
    """Vector search, fanned out across LLM-generated query-variant
    rephrasings when runtime.enable_multi_query is on - shared by
    _dense_and_bm25() and _retrieve_definition() (both dense-eligible
    intents). multi_query=False opts a caller out entirely - used by
    _retrieve_comparison()'s per-entity calls, which already do their own
    fan-out across entities; stacking multi-query fan-out on top would
    multiply cost by N-variants x N-entities, and TRANSLATION never reaches
    retrieval at all (see stream_chat_response() in rag.py)."""
    store = get_vector_store()
    variants = await _maybe_generate_query_variants(ctx, query_text) if multi_query else [query_text]

    if len(variants) == 1:
        return await store.search(ctx.workspace_id, ctx.conversation_id, base_vector, pool_size)

    embeddings = await get_embeddings()
    per_variant_results = [await store.search(ctx.workspace_id, ctx.conversation_id, base_vector, pool_size)]
    for variant in variants[1:]:
        variant_vector = await embeddings.embed_query(variant)
        per_variant_results.append(
            await store.search(ctx.workspace_id, ctx.conversation_id, variant_vector, pool_size)
        )
    return _fuse_ranked_lists(
        [(f"variant{i}", results, 1.0) for i, results in enumerate(per_variant_results)]
    )


async def _dense_and_bm25(
    ctx: RetrievalContext,
    query_vector: list[float],
    query_text: str,
    pool_size: int,
    *,
    multi_query: bool = True,
) -> tuple[list[dict[str, object]], list[dict[str, object]]]:
    store = get_vector_store()
    vector_results = await _multi_query_vector_search(
        ctx, query_vector, query_text, pool_size, multi_query=multi_query
    )
    vector_results = _filter_by_similarity(vector_results, ctx.runtime.rag_similarity_threshold)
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
        ctx, ctx.query_vector, ctx.rewritten_query, ctx.runtime.rag_candidate_pool_size
    )
    return _resolve_fusion(ctx, vector_results, bm25_results)


async def _retrieve_definition(ctx: RetrievalContext) -> list[dict[str, object]]:
    # Definitions are conceptual, not keyword-exact - dense-only under the
    # default "auto" search_type, and BM25 isn't even queried in that case
    # (pure wasted cost - "auto" weights it at 0 anyway, see
    # _resolve_fusion's default_weights=(1.0, 0.0) below). A manual "bm25"/
    # "hybrid" override still works here like any other intent - only then
    # is it worth actually fetching BM25 candidates.
    vector_results = await _multi_query_vector_search(
        ctx, ctx.query_vector, ctx.rewritten_query, ctx.runtime.rag_candidate_pool_size, multi_query=True
    )
    vector_results = _filter_by_similarity(vector_results, ctx.runtime.rag_similarity_threshold)
    bm25_results: list[dict[str, object]] = []
    if ctx.runtime.search_type != "auto":
        store = get_vector_store()
        bm25_results = await store.bm25_search(
            ctx.workspace_id, ctx.conversation_id, ctx.rewritten_query, ctx.runtime.rag_candidate_pool_size
        )
    return _resolve_fusion(ctx, vector_results, bm25_results, default_weights=(1.0, 0.0))


async def _retrieve_specific_fact(ctx: RetrievalContext) -> list[dict[str, object]]:
    # Exact terms matter more than semantic similarity - favor BM25.
    vector_results, bm25_results = await _dense_and_bm25(
        ctx, ctx.query_vector, ctx.rewritten_query, ctx.runtime.rag_candidate_pool_size
    )
    return _resolve_fusion(ctx, vector_results, bm25_results, default_weights=_BM25_FAVORED_WEIGHTS)


async def _retrieve_calculation(ctx: RetrievalContext) -> list[dict[str, object]]:
    # Numbers are exact tokens BM25 handles well - favor BM25, then also
    # surface numeric-content chunks first among the merged results.
    vector_results, bm25_results = await _dense_and_bm25(
        ctx, ctx.query_vector, ctx.rewritten_query, ctx.runtime.rag_candidate_pool_size
    )
    merged = _resolve_fusion(ctx, vector_results, bm25_results, default_weights=_BM25_FAVORED_WEIGHTS)
    numeric = [item for item in merged if _has_numeric_content(str(item.get("text", "")))]
    non_numeric = [item for item in merged if not _has_numeric_content(str(item.get("text", "")))]
    return numeric + non_numeric


async def _retrieve_summary(ctx: RetrievalContext) -> list[dict[str, object]]:
    # Wider net than usual - summary needs broad coverage, not narrow precision.
    pool_size = ctx.runtime.rag_candidate_pool_size * 2
    vector_results, bm25_results = await _dense_and_bm25(
        ctx, ctx.query_vector, ctx.rewritten_query, pool_size
    )
    return _resolve_fusion(ctx, vector_results, bm25_results)


async def _retrieve_comparison(ctx: RetrievalContext) -> list[dict[str, object]]:
    if len(ctx.entities) < 2:
        logger.info(
            "COMPARISON retrieval: fewer than 2 entities classified (%d) - falling back to general",
            len(ctx.entities),
        )
        logger.debug("COMPARISON entities: %s", ctx.entities)
        return await _retrieve_general(ctx)

    embeddings = await get_embeddings()
    pool_size = ctx.runtime.rag_candidate_pool_size
    per_entity_ranked: list[list[dict[str, object]]] = []
    for entity in ctx.entities:
        entity_query = f"{ctx.rewritten_query} {entity}"
        entity_vector = await embeddings.embed_query(entity_query)
        # multi_query=False: this loop already fans out per entity - see
        # _multi_query_vector_search()'s docstring for why stacking both
        # would multiply cost by N-variants x N-entities.
        vector_results, bm25_results = await _dense_and_bm25(
            ctx, entity_vector, entity_query, pool_size, multi_query=False
        )
        per_entity_ranked.append(_resolve_fusion(ctx, vector_results, bm25_results))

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
    return reranked[: ctx.runtime.rag_top_k]


async def _postprocess_narrow(
    reranked: list[dict[str, object]], ctx: RetrievalContext
) -> list[dict[str, object]]:
    return reranked[:_NARROW_TOP_K]


async def _postprocess_list(
    reranked: list[dict[str, object]], ctx: RetrievalContext
) -> list[dict[str, object]]:
    deduped = _dedupe_near_identical(reranked)
    return deduped[: ctx.runtime.rag_top_k]


async def _postprocess_timeline(
    reranked: list[dict[str, object]], ctx: RetrievalContext
) -> list[dict[str, object]]:
    top = reranked[: ctx.runtime.rag_top_k]
    with_year = sorted(
        (item for item in top if _extract_year(str(item.get("text", ""))) is not None),
        key=lambda item: _extract_year(str(item.get("text", ""))) or 0,
    )
    without_year = [item for item in top if _extract_year(str(item.get("text", ""))) is None]
    return with_year + without_year


async def _postprocess_summary(
    reranked: list[dict[str, object]], ctx: RetrievalContext
) -> list[dict[str, object]]:
    target = min(ctx.runtime.rag_top_k * _SUMMARY_TOP_K_MULTIPLIER, _SUMMARY_TOP_K_CAP)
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
    anchors = reranked[: ctx.runtime.rag_top_k]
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

    cap = ctx.runtime.rag_top_k * _PROCEDURE_TOP_K_MULTIPLIER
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
