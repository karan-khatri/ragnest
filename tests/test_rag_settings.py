from __future__ import annotations

import pytest

from app.core.config import get_settings
from app.core.exceptions import ServiceError
from app.services.rag_settings import (
    get_active_pipeline_detail,
    get_runtime_settings,
    list_model_providers,
    load_runtime_settings,
    seed_default_pipeline,
    update_runtime_settings,
)

pytestmark = pytest.mark.usefixtures("test_db")


async def test_load_runtime_settings_seeds_from_env_defaults_on_first_boot() -> None:
    env_defaults = get_settings()

    config = await load_runtime_settings()

    assert config.llm_provider == "ollama"
    assert config.llm_model == env_defaults.llm_model
    assert config.chunking_strategy == env_defaults.chunking_strategy
    assert config.embedding_provider == "ollama"
    assert config.reranker_provider == "cross_encoder"
    assert get_runtime_settings() == config


async def test_seed_default_pipeline_is_idempotent() -> None:
    await load_runtime_settings()
    detail_before = await get_active_pipeline_detail()

    await seed_default_pipeline()
    detail_after = await get_active_pipeline_detail()

    assert detail_after.pipeline.id == detail_before.pipeline.id
    assert detail_after.pipeline.version == detail_before.pipeline.version


async def test_update_runtime_settings_inserts_a_new_pipeline_version() -> None:
    await load_runtime_settings()
    detail_before = await get_active_pipeline_detail()

    updated = await update_runtime_settings("admin-1", temperature=0.2, top_k=10)

    assert updated.llm_temperature == 0.2
    assert updated.rag_top_k == 10
    assert get_runtime_settings().llm_temperature == 0.2

    detail_after = await get_active_pipeline_detail()
    assert detail_after.pipeline.id != detail_before.pipeline.id
    assert detail_after.pipeline.version == detail_before.pipeline.version + 1
    assert detail_after.pipeline.created_by == "admin-1"
    # The untouched category (index config) is reused, not re-versioned.
    assert detail_after.pipeline.index_config_id == detail_before.pipeline.index_config_id


async def test_update_runtime_settings_leaves_unspecified_fields_unchanged() -> None:
    await load_runtime_settings()
    before = get_runtime_settings()

    await update_runtime_settings("admin-1", top_k=10)

    after = get_runtime_settings()
    assert after.llm_provider == before.llm_provider
    assert after.chunking_strategy == before.chunking_strategy
    assert after.rag_candidate_pool_size == before.rag_candidate_pool_size


async def test_update_runtime_settings_rejects_an_unknown_search_type() -> None:
    await load_runtime_settings()

    with pytest.raises(ServiceError, match="Invalid value for search_type"):
        await update_runtime_settings("admin-1", search_type="made-up")


@pytest.mark.parametrize(
    "field,value",
    [
        ("temperature", 5.0),
        ("top_p", 0.0),
        ("top_p", 1.5),
        ("top_k", 0),
        ("top_k", 100),
        ("candidate_pool_size", 0),
        ("similarity_threshold", 2.0),
        ("hybrid_alpha", -0.5),
        ("multi_query_count", 1),
        ("multi_query_count", 10),
        ("chunk_size", 10),
        ("semantic_similarity_threshold", 1.5),
    ],
)
async def test_update_runtime_settings_rejects_out_of_range_values(field: str, value: object) -> None:
    await load_runtime_settings()

    with pytest.raises(ServiceError):
        await update_runtime_settings("admin-1", **{field: value})


async def test_update_runtime_settings_rejects_max_tokens_below_one() -> None:
    await load_runtime_settings()

    with pytest.raises(ServiceError, match="max_tokens"):
        await update_runtime_settings("admin-1", max_tokens=0)


async def test_update_runtime_settings_rejects_overlap_not_smaller_than_chunk_size() -> None:
    await load_runtime_settings()

    with pytest.raises(ServiceError, match="chunk_overlap must be smaller than chunk_size"):
        await update_runtime_settings("admin-1", chunk_size=500, chunk_overlap=500)


async def test_update_runtime_settings_validates_overlap_against_the_existing_chunk_size() -> None:
    """Only chunk_overlap is patched - the cross-field check must resolve
    against the currently-stored chunk_size, not just the changed fields."""
    await load_runtime_settings()
    current = get_runtime_settings()

    with pytest.raises(ServiceError, match="chunk_overlap must be smaller than chunk_size"):
        await update_runtime_settings("admin-1", chunk_overlap=current.chunk_size + 1)


async def test_update_runtime_settings_rejects_candidate_pool_smaller_than_top_k() -> None:
    await load_runtime_settings()

    with pytest.raises(ServiceError, match="candidate_pool_size must be at least top_k"):
        await update_runtime_settings("admin-1", top_k=20, candidate_pool_size=5)


async def test_list_model_providers_filters_by_kind() -> None:
    await load_runtime_settings()

    llm_providers = await list_model_providers("llm")
    embedding_providers = await list_model_providers("embedding")

    assert all(p.kind == "llm" for p in llm_providers)
    assert all(p.kind == "embedding" for p in embedding_providers)
    assert {p.provider for p in llm_providers} == {"ollama", "grok"}
