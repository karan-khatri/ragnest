from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock, patch

from app.services.rag_retrieval import (
    Intent,
    RetrievalContext,
    _filter_by_similarity,
    _postprocess_list,
    _postprocess_procedure,
    _postprocess_timeline,
    _reciprocal_rank_fusion,
    _resolve_fusion,
    _retrieve_calculation,
    _retrieve_comparison,
    _retrieve_definition,
    _retrieve_general,
    get_strategy,
)
from app.services.rag_settings import RuntimeRagConfig


def _fake_runtime(**overrides: object) -> RuntimeRagConfig:
    defaults: dict[str, object] = {
        "pipeline_id": "pipeline-1",
        "index_config_id": "index-config-1",
        "llm_provider": "ollama",
        "llm_model": "llama3.2",
        "llm_base_url": None,
        "llm_api_key": None,
        "llm_temperature": 0.7,
        "llm_top_p": 1.0,
        "llm_max_tokens": None,
        "system_prompt": None,
        "response_format": "markdown",
        "enable_streaming": True,
        "enable_citations": True,
        "rag_top_k": 5,
        "rag_candidate_pool_size": 40,
        "rag_similarity_threshold": 0.0,
        "search_type": "auto",
        "hybrid_alpha": 0.5,
        "reranker_provider": "cross_encoder",
        "reranker_model": "cross-encoder/ms-marco-MiniLM-L-6-v2",
        "enable_query_rewrite": True,
        "rewrite_prompt": None,
        "enable_context_compression": True,
        "compression_prompt": None,
        "enable_multi_query": False,
        "multi_query_count": 3,
        "chunking_strategy": "char",
        "chunk_size": 1000,
        "chunk_overlap": 200,
        "semantic_similarity_threshold": 0.6,
        "embedding_provider": "ollama",
        "embedding_model": "mxbai-embed-large",
        "embedding_base_url": None,
    }
    defaults.update(overrides)
    return RuntimeRagConfig(**defaults)  # type: ignore[arg-type]


def _ctx(**overrides: object) -> RetrievalContext:
    runtime_fields = RuntimeRagConfig.__dataclass_fields__
    runtime_overrides = {k: overrides.pop(k) for k in list(overrides) if k in runtime_fields}
    defaults: dict[str, object] = {
        "workspace_id": "workspace-1",
        "conversation_id": None,
        "query_vector": [0.1, 0.2],
        "rewritten_query": "some query",
        "entities": [],
        "runtime": _fake_runtime(**runtime_overrides),
    }
    defaults.update(overrides)
    return RetrievalContext(**defaults)  # type: ignore[arg-type]


def test_reciprocal_rank_fusion_merges_and_dedupes_by_id() -> None:
    vector_results = [
        {"id": "a", "text": "vector-first"},
        {"id": "b", "text": "vector-second"},
    ]
    bm25_results = [
        {"id": "b", "text": "vector-second"},
        {"id": "c", "text": "bm25-second"},
    ]

    merged = _reciprocal_rank_fusion(vector_results, bm25_results)

    # "b" appears in both lists, so its fused score outranks items that only
    # ever appeared in one list, and it's only present once (deduped).
    assert [item["id"] for item in merged] == ["b", "a", "c"]
    assert len(merged) == 3


def test_reciprocal_rank_fusion_attaches_rrf_score() -> None:
    merged = _reciprocal_rank_fusion([{"id": "a", "text": "x"}], [])
    assert merged[0]["rrf_score"] > 0


def test_reciprocal_rank_fusion_weights_favor_the_weighted_source() -> None:
    vector_results = [{"id": "a", "text": "x"}]
    bm25_results = [{"id": "b", "text": "y"}]

    merged = _reciprocal_rank_fusion(vector_results, bm25_results, weights=(1.0, 5.0))

    assert [item["id"] for item in merged] == ["b", "a"]


async def test_retrieve_definition_is_dense_only() -> None:
    fake_vector_store = MagicMock()
    fake_vector_store.search = AsyncMock(return_value=[{"id": "a", "text": "a definition"}])
    fake_vector_store.bm25_search = AsyncMock()

    with patch("app.services.rag_retrieval.get_vector_store", return_value=fake_vector_store):
        results = await _retrieve_definition(_ctx())

    assert [item["id"] for item in results] == ["a"]
    fake_vector_store.bm25_search.assert_not_awaited()


async def test_retrieve_calculation_surfaces_numeric_chunks_first() -> None:
    fake_vector_store = MagicMock()
    fake_vector_store.search = AsyncMock(return_value=[{"id": "a", "text": "no numbers here"}])
    fake_vector_store.bm25_search = AsyncMock(
        return_value=[
            {"id": "a", "text": "no numbers here"},
            {"id": "b", "text": "42 percent of employees"},
        ]
    )

    with patch("app.services.rag_retrieval.get_vector_store", return_value=fake_vector_store):
        results = await _retrieve_calculation(_ctx())

    # "a" outranks "b" by fused RRF score (appears in both lists), but the
    # numeric-content chunk should still be surfaced first for a calculation.
    assert [item["id"] for item in results] == ["b", "a"]


async def test_retrieve_comparison_interleaves_per_entity_results() -> None:
    fake_vector_store = MagicMock()
    fake_vector_store.search = AsyncMock(
        side_effect=[
            [{"id": "alpha-1", "text": "Alpha one"}, {"id": "alpha-2", "text": "Alpha two"}],
            [{"id": "beta-1", "text": "Beta one"}, {"id": "beta-2", "text": "Beta two"}],
        ]
    )
    fake_vector_store.bm25_search = AsyncMock(return_value=[])
    fake_embeddings = MagicMock()
    fake_embeddings.embed_query = AsyncMock(return_value=[0.1, 0.2])

    ctx = _ctx(entities=["Alpha", "Beta"])

    with (
        patch("app.services.rag_retrieval.get_vector_store", return_value=fake_vector_store),
        patch("app.services.rag_retrieval.get_embeddings", return_value=fake_embeddings),
    ):
        results = await _retrieve_comparison(ctx)

    assert [item["id"] for item in results] == ["alpha-1", "beta-1", "alpha-2", "beta-2"]


async def test_retrieve_comparison_falls_back_to_general_with_fewer_than_two_entities() -> None:
    fake_vector_store = MagicMock()
    fake_vector_store.search = AsyncMock(return_value=[{"id": "a", "text": "x"}])
    fake_vector_store.bm25_search = AsyncMock(return_value=[])

    ctx = _ctx(entities=["Alpha"])

    with patch("app.services.rag_retrieval.get_vector_store", return_value=fake_vector_store):
        results = await _retrieve_comparison(ctx)

    assert [item["id"] for item in results] == ["a"]
    # Falls back to a single general search, not one per (nonexistent) entity.
    fake_vector_store.search.assert_awaited_once()


async def test_postprocess_list_drops_near_identical_chunks() -> None:
    reranked = [
        {"id": "a", "text": "Employees get 15 vacation days per year."},
        {"id": "b", "text": "Employees get 15 vacation days each year."},
        {"id": "c", "text": "Sick leave is handled separately."},
    ]

    result = await _postprocess_list(reranked, _ctx())

    assert [item["id"] for item in result] == ["a", "c"]


async def test_postprocess_timeline_sorts_by_extracted_year_keeping_undated_last() -> None:
    reranked = [
        {"id": "no-year", "text": "no date mentioned"},
        {"id": "2020", "text": "launched in 2020"},
        {"id": "1998", "text": "founded in 1998"},
    ]

    result = await _postprocess_timeline(reranked, _ctx())

    assert [item["id"] for item in result] == ["1998", "2020", "no-year"]


async def test_postprocess_procedure_fetches_neighbors_and_orders_by_document_position() -> None:
    anchor = {"id": "anchor", "document_id": "doc-1", "chunk_index": 5, "text": "step 3"}
    neighbor = {"id": "neighbor", "document_id": "doc-1", "chunk_index": 6, "text": "step 4"}

    fake_vector_store = MagicMock()
    fake_vector_store.fetch_chunks_by_document = AsyncMock(return_value=[neighbor])

    with patch("app.services.rag_retrieval.get_vector_store", return_value=fake_vector_store):
        result = await _postprocess_procedure([anchor], _ctx())

    assert [item["id"] for item in result] == ["anchor", "neighbor"]
    fake_vector_store.fetch_chunks_by_document.assert_awaited_once_with("doc-1", [4, 6])


def test_get_strategy_falls_back_to_general_for_translation() -> None:
    # Translation is intentionally absent from the dispatch table - it's
    # handled entirely in rag.py before retrieval is ever reached - but
    # get_strategy() should still fail open rather than raise.
    strategy = get_strategy(Intent.TRANSLATION)
    assert strategy is get_strategy(Intent.GENERAL)


def test_filter_by_similarity_is_a_noop_when_threshold_is_zero() -> None:
    results = [{"id": "a", "distance": 0.9}]
    assert _filter_by_similarity(results, 0.0) == results


def test_filter_by_similarity_drops_results_below_the_threshold() -> None:
    results = [
        {"id": "close", "distance": 0.1},  # similarity 0.9
        {"id": "far", "distance": 0.8},  # similarity 0.2
    ]
    filtered = _filter_by_similarity(results, threshold=0.5)
    assert [item["id"] for item in filtered] == ["close"]


def test_resolve_fusion_auto_preserves_the_callers_default_weights() -> None:
    vector_results = [{"id": "a", "text": "x"}]
    bm25_results = [{"id": "b", "text": "y"}]
    ctx = _ctx(search_type="auto")

    result = _resolve_fusion(ctx, vector_results, bm25_results, default_weights=(1.0, 5.0))

    # Same as calling _reciprocal_rank_fusion directly with those weights -
    # "auto" must not silently override a strategy's own tuning.
    assert [item["id"] for item in result] == ["b", "a"]


def test_resolve_fusion_dense_ignores_bm25_entirely() -> None:
    vector_results = [{"id": "a", "text": "x"}]
    bm25_results = [{"id": "b", "text": "y"}]
    ctx = _ctx(search_type="dense")

    result = _resolve_fusion(ctx, vector_results, bm25_results)

    assert [item["id"] for item in result] == ["a"]


def test_resolve_fusion_bm25_ignores_vector_entirely() -> None:
    vector_results = [{"id": "a", "text": "x"}]
    bm25_results = [{"id": "b", "text": "y"}]
    ctx = _ctx(search_type="bm25")

    result = _resolve_fusion(ctx, vector_results, bm25_results)

    assert [item["id"] for item in result] == ["b"]


def test_resolve_fusion_hybrid_uses_the_configured_alpha() -> None:
    vector_results = [{"id": "a", "text": "x"}]
    bm25_results = [{"id": "b", "text": "y"}]
    ctx = _ctx(search_type="hybrid", hybrid_alpha=0.9)

    result = _resolve_fusion(ctx, vector_results, bm25_results)

    # alpha=0.9 heavily favors the vector result over bm25 (weight 0.1).
    assert [item["id"] for item in result] == ["a", "b"]


async def test_retrieve_general_applies_a_manual_search_type_override() -> None:
    """End-to-end: a non-"auto" search_type flows from ctx.runtime through
    _dense_and_bm25/_resolve_fusion and actually changes what comes back,
    not just the internal fusion helper in isolation."""
    fake_vector_store = MagicMock()
    fake_vector_store.search = AsyncMock(return_value=[{"id": "vector-only", "text": "x"}])
    fake_vector_store.bm25_search = AsyncMock(return_value=[{"id": "bm25-only", "text": "y"}])

    ctx = _ctx(search_type="dense")

    with patch("app.services.rag_retrieval.get_vector_store", return_value=fake_vector_store):
        results = await _retrieve_general(ctx)

    assert [item["id"] for item in results] == ["vector-only"]


async def test_retrieve_general_fans_out_across_multi_query_variants() -> None:
    fake_vector_store = MagicMock()
    fake_vector_store.search = AsyncMock(
        side_effect=[
            [{"id": "orig-1", "text": "x"}],
            [{"id": "variant-1", "text": "y"}],
        ]
    )
    fake_vector_store.bm25_search = AsyncMock(return_value=[])
    fake_embeddings = MagicMock()
    fake_embeddings.embed_query = AsyncMock(return_value=[0.5, 0.5])
    fake_llm = MagicMock()

    async def fake_stream_generate(messages, **_kwargs):
        yield "a differently worded query"

    fake_llm.stream_generate = fake_stream_generate

    ctx = _ctx(enable_multi_query=True, multi_query_count=2)

    with (
        patch("app.services.rag_retrieval.get_vector_store", return_value=fake_vector_store),
        patch("app.services.rag_retrieval.get_embeddings", return_value=fake_embeddings),
        patch("app.services.rag_retrieval.get_llm_provider", return_value=fake_llm),
    ):
        results = await _retrieve_general(ctx)

    assert fake_vector_store.search.await_count == 2
    assert {item["id"] for item in results} == {"orig-1", "variant-1"}


async def test_retrieve_general_multi_query_fails_open_on_llm_error() -> None:
    fake_vector_store = MagicMock()
    fake_vector_store.search = AsyncMock(return_value=[{"id": "orig-1", "text": "x"}])
    fake_vector_store.bm25_search = AsyncMock(return_value=[])
    fake_llm = MagicMock()

    async def failing_stream(messages, **_kwargs):
        raise RuntimeError("llm unreachable")
        yield  # pragma: no cover

    fake_llm.stream_generate = failing_stream

    ctx = _ctx(enable_multi_query=True, multi_query_count=3)

    with (
        patch("app.services.rag_retrieval.get_vector_store", return_value=fake_vector_store),
        patch("app.services.rag_retrieval.get_llm_provider", return_value=fake_llm),
    ):
        results = await _retrieve_general(ctx)

    # Falls back to a single search with the original query - not 3.
    fake_vector_store.search.assert_awaited_once()
    assert [item["id"] for item in results] == ["orig-1"]
