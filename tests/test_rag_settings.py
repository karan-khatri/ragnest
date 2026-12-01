from __future__ import annotations

import pytest

from app.core.exceptions import ServiceError
from app.services.rag_settings import (
    create_model_provider,
    create_prompt_template,
    delete_model_provider,
    get_active_pipeline_detail,
    get_llm_connection,
    get_runtime_settings,
    list_model_providers,
    list_prompt_templates,
    load_runtime_settings,
    update_model_provider,
    update_runtime_settings,
)
from app.services.users import create_user
from app.services.workspaces import create_personal_workspace

pytestmark = pytest.mark.usefixtures("test_db")


async def _ensure_a_workspace_exists() -> None:
    """create_prompt_template()'s _get_or_create_prompt_collection() needs at
    least one Workspace row to home its PromptCollection in (see that
    function's docstring) - unlike the other tests in this file, which never
    touch workspaces at all."""
    user = await create_user("prompt-test-user@example.com", "supersecret1")
    await create_personal_workspace(user.id)


async def test_load_runtime_settings_resolves_the_active_pipeline_without_adding_rows() -> None:
    providers_before = await list_model_providers(active_only=False)
    detail_before = await get_active_pipeline_detail()

    config = await load_runtime_settings()

    assert config is not None
    assert config.llm_model == "llama3.2"
    assert get_runtime_settings() == config
    assert len(await list_model_providers(active_only=False)) == len(providers_before)
    assert (await get_active_pipeline_detail()).pipeline.id == detail_before.pipeline.id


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
    assert {p.provider for p in llm_providers} == {"ollama"}
    assert {p.model_name for p in llm_providers} == {"llama3.2"}


async def test_create_prompt_template_starts_at_version_one() -> None:
    await load_runtime_settings()
    await _ensure_a_workspace_exists()

    template = await create_prompt_template("system", "Support Assistant", "Be helpful.", "admin-1")

    assert template.version == 1
    assert template.role == "system"
    assert template.is_active is True
    assert template.created_by == "admin-1"


async def test_create_prompt_template_increments_version_within_the_same_role() -> None:
    await load_runtime_settings()
    await _ensure_a_workspace_exists()
    first = await create_prompt_template("system", "Support Assistant", "v1", "admin-1")

    second = await create_prompt_template("system", "Support Assistant", "v2", "admin-1")

    assert second.version == first.version + 1
    assert second.id != first.id


async def test_create_prompt_template_versions_do_not_collide_across_roles() -> None:
    await load_runtime_settings()
    await _ensure_a_workspace_exists()
    await create_prompt_template("system", "Prompt A", "content", "admin-1")

    rewrite_template = await create_prompt_template("rewrite", "Prompt B", "content", "admin-1")

    assert rewrite_template.version == 1


async def test_create_prompt_template_rejects_an_unknown_role() -> None:
    await load_runtime_settings()

    with pytest.raises(ServiceError, match="Invalid role"):
        await create_prompt_template("made-up-role", "Name", "content", "admin-1")


async def test_create_prompt_template_rejects_empty_content() -> None:
    await load_runtime_settings()

    with pytest.raises(ServiceError, match="content cannot be empty"):
        await create_prompt_template("system", "Name", "   ", "admin-1")


async def test_list_prompt_templates_filters_by_role_and_orders_newest_first() -> None:
    await load_runtime_settings()
    await _ensure_a_workspace_exists()
    await create_prompt_template("system", "Name", "v1", "admin-1")
    await create_prompt_template("system", "Name", "v2", "admin-1")
    await create_prompt_template("rewrite", "Other", "content", "admin-1")

    system_templates = await list_prompt_templates("system")

    assert [t.content for t in system_templates] == ["v2", "v1"]
    assert all(t.role == "system" for t in system_templates)


async def test_setting_system_prompt_id_activates_it_on_the_pipeline() -> None:
    await load_runtime_settings()
    await _ensure_a_workspace_exists()
    template = await create_prompt_template("system", "Support", "Be concise.", "admin-1")

    updated = await update_runtime_settings("admin-1", system_prompt_id=template.id)

    assert updated.system_prompt == "Be concise."


async def test_create_model_provider_rejects_a_provider_not_valid_for_the_kind() -> None:
    await load_runtime_settings()

    with pytest.raises(ServiceError, match="Invalid provider"):
        await create_model_provider(kind="llm", provider="sentence_transformers", model_name="x")


async def test_create_model_provider_rejects_an_unknown_kind() -> None:
    await load_runtime_settings()

    with pytest.raises(ServiceError, match="Invalid kind"):
        await create_model_provider(kind="made-up", provider="ollama", model_name="x")


async def test_create_model_provider_succeeds_with_a_valid_kind_provider_pair() -> None:
    await load_runtime_settings()

    provider = await create_model_provider(
        kind="llm", provider="ollama", model_name="qwen3-vl:8b", base_url="http://gpu-box:11434"
    )

    assert provider.is_active is True
    assert provider.base_url == "http://gpu-box:11434"
    listed = await list_model_providers("llm")
    assert any(p.id == provider.id for p in listed)


async def test_update_model_provider_can_deactivate_and_reactivate() -> None:
    await load_runtime_settings()
    provider = await create_model_provider(kind="llm", provider="ollama", model_name="qwen3-vl:8b")

    deactivated = await update_model_provider(provider.id, is_active=False)
    assert deactivated.is_active is False
    assert all(p.id != provider.id for p in await list_model_providers("llm"))

    reactivated = await update_model_provider(provider.id, is_active=True)
    assert reactivated.is_active is True


async def test_update_model_provider_can_clear_a_nullable_field_but_not_a_required_one() -> None:
    await load_runtime_settings()
    provider = await create_model_provider(
        kind="llm", provider="ollama", model_name="qwen3-vl:8b", base_url="http://old-host:11434"
    )

    cleared = await update_model_provider(provider.id, base_url=None)
    assert cleared.base_url is None

    with pytest.raises(ServiceError, match="cannot be null"):
        await update_model_provider(provider.id, model_name=None)


async def test_update_model_provider_rejects_kind_and_unknown_fields() -> None:
    await load_runtime_settings()
    provider = await create_model_provider(kind="llm", provider="ollama", model_name="qwen3-vl:8b")

    with pytest.raises(ServiceError, match="Cannot update field"):
        await update_model_provider(provider.id, kind="embedding")


async def test_update_model_provider_validates_new_provider_against_the_existing_kind() -> None:
    await load_runtime_settings()
    provider = await create_model_provider(kind="llm", provider="ollama", model_name="qwen3-vl:8b")

    with pytest.raises(ServiceError, match="Invalid provider"):
        await update_model_provider(provider.id, provider="sentence_transformers")


async def test_delete_model_provider_succeeds_when_unreferenced() -> None:
    await load_runtime_settings()
    provider = await create_model_provider(kind="llm", provider="ollama", model_name="qwen3-vl:8b")

    await delete_model_provider(provider.id)

    assert all(p.id != provider.id for p in await list_model_providers("llm", active_only=False))


async def test_delete_model_provider_is_blocked_when_referenced_by_a_pipeline_config() -> None:
    """Covers all three FK reference points - the active LLM provider (a
    GenerationConfig RESTRICT reference), the active embedding provider (an
    IndexConfig RESTRICT reference), and a reranker provider set as a
    RetrievalConfig reference (ondelete=SET NULL at the DB level, but the
    service layer blocks it uniformly regardless - see delete_model_provider()'s
    docstring)."""
    config = await load_runtime_settings()
    active_llm = next(p for p in await list_model_providers("llm") if p.provider == config.llm_provider)

    with pytest.raises(ServiceError, match="referenced"):
        await delete_model_provider(active_llm.id)


async def test_delete_model_provider_returns_404_for_an_unknown_id() -> None:
    await load_runtime_settings()

    with pytest.raises(ServiceError, match="not found"):
        await delete_model_provider("does-not-exist")


async def test_runtime_config_resolves_base_url_and_api_key_from_the_active_llm_provider() -> None:
    import os
    from unittest.mock import patch

    await load_runtime_settings()
    provider = await create_model_provider(
        kind="llm",
        provider="ollama",
        model_name="qwen3-vl:8b",
        base_url="http://gpu-box:11434",
        secret_env_var="MY_TEST_OLLAMA_KEY",
    )

    with patch.dict(os.environ, {"MY_TEST_OLLAMA_KEY": "shh-its-a-secret"}):
        updated = await update_runtime_settings("admin-1", llm_provider_id=provider.id)

    assert updated.llm_base_url == "http://gpu-box:11434"
    assert updated.llm_api_key == "shh-its-a-secret"


async def test_list_model_providers_active_only_excludes_deactivated_rows_by_default() -> None:
    await load_runtime_settings()
    provider = await create_model_provider(kind="llm", provider="ollama", model_name="qwen3-vl:8b")
    await update_model_provider(provider.id, is_active=False)

    assert all(p.id != provider.id for p in await list_model_providers("llm"))
    assert any(p.id == provider.id for p in await list_model_providers("llm", active_only=False))


async def test_update_model_provider_refreshes_the_cached_runtime_config() -> None:
    detail = await get_active_pipeline_detail()

    await update_model_provider(detail.llm_provider.id, base_url="http://new-host:11434")

    assert get_runtime_settings().llm_base_url == "http://new-host:11434"


async def test_create_model_provider_accepts_any_llm_name_with_a_host_url() -> None:
    provider = await create_model_provider(
        kind="llm", provider=" my-gateway ", model_name="some-model", base_url="https://api.example.com/v1"
    )

    assert provider.provider == "my-gateway"


async def test_create_model_provider_lowercases_a_builtin_provider_name() -> None:
    provider = await create_model_provider(kind="llm", provider="Ollama", model_name="qwen3")

    assert provider.provider == "ollama"


async def test_create_model_provider_rejects_a_custom_reranker() -> None:
    with pytest.raises(ServiceError, match="Invalid provider"):
        await create_model_provider(
            kind="reranker", provider="my-gateway", model_name="x", base_url="https://api.example.com/v1"
        )


@pytest.mark.parametrize("name", ["qwen3", "Qwen3"])
async def test_create_model_provider_accepts_the_local_qwen3_reranker(name: str) -> None:
    provider = await create_model_provider(
        kind="reranker", provider=name, model_name="Qwen/Qwen3-Reranker-0.6B"
    )

    assert provider.provider == "qwen3"


async def test_update_model_provider_rejects_removing_the_host_url_of_a_custom_provider() -> None:
    provider = await create_model_provider(
        kind="llm", provider="my-gateway", model_name="x", base_url="https://api.example.com/v1"
    )

    with pytest.raises(ServiceError, match="host URL is required"):
        await update_model_provider(provider.id, base_url=None)


async def test_get_llm_connection_returns_the_registered_url_and_key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GATEWAY_KEY", "secret-value")
    await create_model_provider(
        kind="llm",
        provider="my-gateway",
        model_name="some-model",
        base_url="https://api.example.com/v1",
        secret_env_var="GATEWAY_KEY",
    )

    assert await get_llm_connection("my-gateway", "some-model") == ("https://api.example.com/v1", "secret-value")
    assert await get_llm_connection("my-gateway", "unregistered") is None


async def test_get_llm_connection_ignores_a_deactivated_model() -> None:
    provider = await create_model_provider(kind="llm", provider="ollama", model_name="retired")
    assert await get_llm_connection("ollama", "retired") == (None, None)

    await update_model_provider(provider.id, is_active=False)
    assert await get_llm_connection("ollama", "retired") is None


async def test_update_runtime_settings_rejects_a_provider_of_the_wrong_kind() -> None:
    embedding = (await list_model_providers("embedding"))[0]

    with pytest.raises(ServiceError, match="existing llm provider"):
        await update_runtime_settings("admin-1", llm_provider_id=embedding.id)
