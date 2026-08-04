from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock, patch

from app.core.config import Settings
from app.services.rag_retrieval import (
    Intent,
    RetrievalContext,
    _postprocess_list,
    _postprocess_procedure,
    _postprocess_timeline,
    _reciprocal_rank_fusion,
    _retrieve_calculation,
    _retrieve_comparison,
    _retrieve_definition,
    get_strategy,
)


def _ctx(**overrides: object) -> RetrievalContext:
    defaults: dict[str, object] = {
        "workspace_id": "workspace-1",
        "conversation_id": None,
        "query_vector": [0.1, 0.2],
        "rewritten_query": "some query",
        "entities": [],
        "settings": Settings(rag_top_k=5, rag_candidate_pool_size=40),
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
    fake_embeddings.embed = AsyncMock(return_value=[0.1, 0.2])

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

    result = await _postprocess_list(reranked, _ctx(settings=Settings(rag_top_k=5)))

    assert [item["id"] for item in result] == ["a", "c"]


async def test_postprocess_timeline_sorts_by_extracted_year_keeping_undated_last() -> None:
    reranked = [
        {"id": "no-year", "text": "no date mentioned"},
        {"id": "2020", "text": "launched in 2020"},
        {"id": "1998", "text": "founded in 1998"},
    ]

    result = await _postprocess_timeline(reranked, _ctx(settings=Settings(rag_top_k=5)))

    assert [item["id"] for item in result] == ["1998", "2020", "no-year"]


async def test_postprocess_procedure_fetches_neighbors_and_orders_by_document_position() -> None:
    anchor = {"id": "anchor", "document_id": "doc-1", "chunk_index": 5, "text": "step 3"}
    neighbor = {"id": "neighbor", "document_id": "doc-1", "chunk_index": 6, "text": "step 4"}

    fake_vector_store = MagicMock()
    fake_vector_store.fetch_chunks_by_document = AsyncMock(return_value=[neighbor])

    with patch("app.services.rag_retrieval.get_vector_store", return_value=fake_vector_store):
        result = await _postprocess_procedure([anchor], _ctx(settings=Settings(rag_top_k=5)))

    assert [item["id"] for item in result] == ["anchor", "neighbor"]
    fake_vector_store.fetch_chunks_by_document.assert_awaited_once_with("doc-1", [4, 6])


def test_get_strategy_falls_back_to_general_for_translation() -> None:
    # Translation is intentionally absent from the dispatch table - it's
    # handled entirely in rag.py before retrieval is ever reached - but
    # get_strategy() should still fail open rather than raise.
    strategy = get_strategy(Intent.TRANSLATION)
    assert strategy is get_strategy(Intent.GENERAL)
