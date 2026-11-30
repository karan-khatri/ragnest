from __future__ import annotations

import asyncio

import pytest
from fastapi.testclient import TestClient

from app.core.exceptions import ServiceError
from app.main import create_app
from app.services.documents import create_document
from app.services.permissions import bootstrap_grant_platform_role
from app.services.rag_settings import (
    create_model_provider,
    find_active_pipeline_detail,
    get_runtime_settings,
    list_model_providers,
    load_runtime_settings,
    update_runtime_settings,
)

pytestmark = pytest.mark.usefixtures("empty_db")


async def test_a_fresh_install_has_no_providers_and_no_pipeline() -> None:
    assert await load_runtime_settings() is None
    assert await list_model_providers(active_only=False) == []
    assert await find_active_pipeline_detail() is None


async def test_using_the_pipeline_before_it_is_configured_raises_a_409() -> None:
    with pytest.raises(ServiceError, match="isn't configured yet") as error:
        get_runtime_settings()
    assert error.value.status_code == 409

    with pytest.raises(ServiceError, match="isn't configured yet"):
        await create_document("a.pdf", "user-1", "workspace-1")


async def test_the_first_pipeline_requires_both_an_llm_and_an_embedding_model() -> None:
    llm = await create_model_provider(kind="llm", provider="ollama", model_name="llama3.2")

    with pytest.raises(ServiceError, match="both an LLM and an embedding model"):
        await update_runtime_settings("admin-1", llm_provider_id=llm.id)

    assert await find_active_pipeline_detail() is None


async def test_the_first_update_creates_version_one_with_reranking_off() -> None:
    llm = await create_model_provider(kind="llm", provider="ollama", model_name="llama3.2")
    embedding = await create_model_provider(kind="embedding", provider="ollama", model_name="mxbai-embed-large")

    config = await update_runtime_settings(
        "admin-1", llm_provider_id=llm.id, embedding_provider_id=embedding.id, top_k=7
    )

    detail = await find_active_pipeline_detail()
    assert detail is not None
    assert detail.pipeline.version == 1
    assert detail.pipeline.created_by == "admin-1"
    assert config.rag_top_k == 7
    assert config.reranker_provider is None
    assert get_runtime_settings() == config


async def test_the_first_pipeline_validates_cross_field_rules() -> None:
    llm = await create_model_provider(kind="llm", provider="ollama", model_name="llama3.2")
    embedding = await create_model_provider(kind="embedding", provider="ollama", model_name="mxbai-embed-large")

    with pytest.raises(ServiceError, match="candidate_pool_size"):
        await update_runtime_settings(
            "admin-1", llm_provider_id=llm.id, embedding_provider_id=embedding.id, candidate_pool_size=2
        )

    assert await find_active_pipeline_detail() is None


def _admin_headers_and_client():
    client = TestClient(create_app())
    credentials = {"email": "setup-admin@example.com", "password": "supersecret1"}
    user_id = client.post("/api/v1/auth/register", json=credentials).json()["data"]["id"]
    login = {"username": credentials["email"], "password": credentials["password"]}
    token = client.post("/api/v1/auth/login", data=login).json()["access_token"]
    return client, user_id, {"Authorization": f"Bearer {token}"}


async def test_an_admin_can_set_up_the_pipeline_over_the_api() -> None:
    client, user_id, headers = await asyncio.to_thread(_admin_headers_and_client)
    await bootstrap_grant_platform_role(user_id, "platform_admin")

    initial = client.get("/api/v1/admin/rag-settings", headers=headers)
    assert initial.status_code == 200
    assert initial.json()["data"] is None

    ids = {}
    for kind in ("llm", "embedding"):
        response = client.post(
            "/api/v1/admin/model-providers",
            headers=headers,
            json={
                "kind": kind,
                "provider": "my-gateway",
                "model_name": f"{kind}-model",
                "base_url": "https://api.example.com/v1",
            },
        )
        assert response.status_code == 200
        ids[kind] = response.json()["data"]["id"]

    created = client.patch(
        "/api/v1/admin/rag-settings",
        headers=headers,
        json={"llm_provider_id": ids["llm"], "embedding_provider_id": ids["embedding"]},
    )
    assert created.status_code == 200
    assert created.json()["data"]["pipeline_version"] == 1
    assert created.json()["data"]["warning"] is None


async def test_sending_a_message_before_setup_explains_why_and_saves_nothing() -> None:
    client, _, headers = await asyncio.to_thread(_admin_headers_and_client)
    workspace_id = client.get("/api/v1/workspaces", headers=headers).json()["data"][0]["id"]
    conversation = client.post("/api/v1/conversations", headers=headers, json={"workspace_id": workspace_id})
    conversation_id = conversation.json()["data"]["id"]

    response = client.post(
        f"/api/v1/conversations/{conversation_id}/messages", headers=headers, json={"content": "hello"}
    )

    assert response.status_code == 409
    assert "isn't configured yet" in response.json()["message"]
    detail = client.get(f"/api/v1/conversations/{conversation_id}", headers=headers)
    assert detail.json()["data"]["messages"] == []
