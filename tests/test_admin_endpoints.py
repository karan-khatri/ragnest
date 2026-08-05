from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.services.rag_settings import load_runtime_settings
from app.services.users import get_user_by_email, update_user

pytestmark = pytest.mark.usefixtures("test_db")


def _register_and_login(client: TestClient, email: str, password: str = "supersecret1") -> str:
    client.post("/api/v1/auth/register", json={"email": email, "password": password})
    login_response = client.post(
        "/api/v1/auth/login", data={"username": email, "password": password}
    )
    return login_response.json()["access_token"]  # type: ignore[no-any-return]


async def _promote_to_admin(email: str) -> None:
    user = await get_user_by_email(email)
    assert user is not None
    await update_user(user.id, role="admin")


async def test_normal_user_cannot_access_admin_endpoints() -> None:
    client = TestClient(app)
    token = _register_and_login(client, "normal-user@example.com")
    headers = {"Authorization": f"Bearer {token}"}

    assert client.get("/api/v1/admin/users", headers=headers).status_code == 403
    assert client.get("/api/v1/admin/workspaces", headers=headers).status_code == 403


async def test_admin_can_list_and_update_users() -> None:
    client = TestClient(app)
    admin_token = _register_and_login(client, "admin-user@example.com")
    _register_and_login(client, "regular-user@example.com")
    await _promote_to_admin("admin-user@example.com")
    headers = {"Authorization": f"Bearer {admin_token}"}

    list_response = client.get("/api/v1/admin/users", headers=headers)
    assert list_response.status_code == 200
    emails = {user["email"] for user in list_response.json()["data"]}
    assert emails == {"admin-user@example.com", "regular-user@example.com"}

    target = next(
        user for user in list_response.json()["data"] if user["email"] == "regular-user@example.com"
    )
    patch_response = client.patch(
        f"/api/v1/admin/users/{target['id']}", json={"is_active": False}, headers=headers
    )
    assert patch_response.status_code == 200
    assert patch_response.json()["data"]["is_active"] is False


async def test_admin_can_see_all_workspaces_platform_wide() -> None:
    client = TestClient(app)
    admin_token = _register_and_login(client, "admin-workspace@example.com")
    _register_and_login(client, "other-workspace-owner@example.com")
    await _promote_to_admin("admin-workspace@example.com")
    headers = {"Authorization": f"Bearer {admin_token}"}

    response = client.get("/api/v1/admin/workspaces", headers=headers)
    assert response.status_code == 200
    names = [workspace["name"] for workspace in response.json()["data"]]
    assert names == ["Personal", "Personal"]


async def test_normal_user_cannot_access_rag_settings() -> None:
    await load_runtime_settings()
    client = TestClient(app)
    token = _register_and_login(client, "normal-rag-user@example.com")
    headers = {"Authorization": f"Bearer {token}"}

    assert client.get("/api/v1/admin/rag-settings", headers=headers).status_code == 403
    assert (
        client.patch(
            "/api/v1/admin/rag-settings", json={"reranker_provider": "none"}, headers=headers
        ).status_code
        == 403
    )


async def test_admin_can_get_and_patch_rag_settings() -> None:
    await load_runtime_settings()
    client = TestClient(app)
    admin_token = _register_and_login(client, "admin-rag@example.com")
    await _promote_to_admin("admin-rag@example.com")
    headers = {"Authorization": f"Bearer {admin_token}"}

    get_response = client.get("/api/v1/admin/rag-settings", headers=headers)
    assert get_response.status_code == 200
    assert get_response.json()["data"]["reranker_provider"] == "cross_encoder"

    patch_response = client.patch(
        "/api/v1/admin/rag-settings", json={"reranker_provider": "none"}, headers=headers
    )
    assert patch_response.status_code == 200
    assert patch_response.json()["data"]["reranker_provider"] == "none"
    assert patch_response.json()["data"]["warning"] is None

    confirm_response = client.get("/api/v1/admin/rag-settings", headers=headers)
    assert confirm_response.json()["data"]["reranker_provider"] == "none"


async def test_patching_embedding_provider_returns_a_reingestion_warning() -> None:
    await load_runtime_settings()
    client = TestClient(app)
    admin_token = _register_and_login(client, "admin-embed@example.com")
    await _promote_to_admin("admin-embed@example.com")
    headers = {"Authorization": f"Bearer {admin_token}"}

    response = client.patch(
        "/api/v1/admin/rag-settings",
        json={"embedding_provider": "sentence_transformers"},
        headers=headers,
    )

    assert response.status_code == 200
    assert "re-ingested" in response.json()["data"]["warning"]


async def test_patching_rag_settings_with_an_invalid_value_returns_400() -> None:
    await load_runtime_settings()
    client = TestClient(app)
    admin_token = _register_and_login(client, "admin-invalid@example.com")
    await _promote_to_admin("admin-invalid@example.com")
    headers = {"Authorization": f"Bearer {admin_token}"}

    response = client.patch(
        "/api/v1/admin/rag-settings", json={"llm_provider": "made-up"}, headers=headers
    )

    assert response.status_code == 400
