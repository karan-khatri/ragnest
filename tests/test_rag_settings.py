from __future__ import annotations

import pytest

from app.core.config import get_settings
from app.core.exceptions import ServiceError
from app.services.rag_settings import (
    get_runtime_settings,
    get_settings_row,
    load_runtime_settings,
    update_runtime_settings,
)

pytestmark = pytest.mark.usefixtures("test_db")


async def test_load_runtime_settings_seeds_from_env_defaults_on_first_boot() -> None:
    env_defaults = get_settings()

    config = await load_runtime_settings()

    assert config.llm_provider == env_defaults.llm_provider
    assert config.llm_model == env_defaults.llm_model
    assert config.chunking_strategy == env_defaults.chunking_strategy
    assert config.embedding_provider == env_defaults.embedding_provider
    assert config.reranker_provider == env_defaults.reranker_provider
    assert get_runtime_settings() == config


async def test_load_runtime_settings_does_not_reseed_an_existing_row() -> None:
    await load_runtime_settings()
    await update_runtime_settings("user-1", llm_model="custom-model")

    config = await load_runtime_settings()

    assert config.llm_model == "custom-model"


async def test_update_runtime_settings_persists_and_updates_the_in_memory_cache() -> None:
    await load_runtime_settings()

    updated = await update_runtime_settings("admin-1", reranker_provider="none")

    assert updated.reranker_provider == "none"
    assert get_runtime_settings().reranker_provider == "none"

    row = await get_settings_row()
    assert row.reranker_provider == "none"
    assert row.updated_by == "admin-1"


async def test_update_runtime_settings_leaves_unspecified_fields_unchanged() -> None:
    await load_runtime_settings()
    before = get_runtime_settings()

    await update_runtime_settings("admin-1", reranker_provider="none")

    after = get_runtime_settings()
    assert after.llm_provider == before.llm_provider
    assert after.chunking_strategy == before.chunking_strategy


async def test_update_runtime_settings_rejects_an_unknown_provider_value() -> None:
    await load_runtime_settings()

    with pytest.raises(ServiceError, match="Invalid value for llm_provider"):
        await update_runtime_settings("admin-1", llm_provider="made-up-provider")


async def test_update_runtime_settings_rejects_a_blank_model_name() -> None:
    await load_runtime_settings()

    with pytest.raises(ServiceError, match="cannot be blank"):
        await update_runtime_settings("admin-1", llm_model="   ")
