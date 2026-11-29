from __future__ import annotations

from unittest.mock import AsyncMock, patch

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.services.permissions import bootstrap_grant_platform_role
from app.services.rag_settings import list_model_providers, load_runtime_settings
from app.services.users import get_user_by_email

pytestmark = pytest.mark.usefixtures("test_db")


def _register_and_login(client: TestClient, email: str, password: str = "supersecret1") -> str:
    client.post("/api/v1/auth/register", json={"email": email, "password": password})
    login_response = client.post(
        "/api/v1/auth/login", data={"username": email, "password": password}
    )
    return login_response.json()["access_token"]  # type: ignore[no-any-return]


async def _promote_to_admin(email: str) -> None:
    # bootstrap_grant_platform_role(), not grant_platform_role(): under the
    # strict rank rule nobody - not even an existing platform_admin - can
    # ever grant the rank-0 platform_admin role to anyone via the normal
    # actor-gated path (it's "a role at your own rank"). This mirrors how a
    # real deployment's first (or an additional) admin gets created - a
    # direct out-of-band action, not a self-service API call.
    user = await get_user_by_email(email)
    assert user is not None
    await bootstrap_grant_platform_role(user.id, "platform_admin")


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


async def test_admin_cannot_grant_platform_admin_to_another_user() -> None:
    # Confirmed, deliberate consequence of the strict rank rule: platform_admin
    # is rank 0, and no actor - not even an existing platform_admin - can
    # ever grant a role at or above their own rank to anyone, including a
    # second admin account. bootstrap_grant_platform_role() (not reachable
    # via any endpoint) is the sanctioned way to do that.
    client = TestClient(app)
    admin_token = _register_and_login(client, "role-admin@example.com")
    _register_and_login(client, "future-admin@example.com")
    await _promote_to_admin("role-admin@example.com")
    headers = {"Authorization": f"Bearer {admin_token}"}

    target_id = next(
        u["id"]
        for u in client.get("/api/v1/admin/users", headers=headers).json()["data"]
        if u["email"] == "future-admin@example.com"
    )

    grant_response = client.patch(
        f"/api/v1/admin/users/{target_id}/role",
        json={"role": "platform_admin", "grant": True},
        headers=headers,
    )
    assert grant_response.status_code == 403


async def test_admin_can_grant_and_revoke_a_custom_platform_role_and_it_is_audited() -> None:
    client = TestClient(app)
    admin_token = _register_and_login(client, "role-admin-2@example.com")
    _register_and_login(client, "future-support@example.com")
    await _promote_to_admin("role-admin-2@example.com")
    headers = {"Authorization": f"Bearer {admin_token}"}

    create_role_response = client.post(
        "/api/v1/admin/roles",
        json={"name": "support", "scope": "platform", "rank": 50, "permissions": []},
        headers=headers,
    )
    assert create_role_response.status_code == 200

    target_id = next(
        u["id"]
        for u in client.get("/api/v1/admin/users", headers=headers).json()["data"]
        if u["email"] == "future-support@example.com"
    )

    grant_response = client.patch(
        f"/api/v1/admin/users/{target_id}/role",
        json={"role": "support", "grant": True},
        headers=headers,
    )
    assert grant_response.status_code == 200
    assert "support" in grant_response.json()["data"]["roles"]

    revoke_response = client.patch(
        f"/api/v1/admin/users/{target_id}/role",
        json={"role": "support", "grant": False},
        headers=headers,
    )
    assert revoke_response.status_code == 200
    assert "support" not in revoke_response.json()["data"]["roles"]

    audit_response = client.get("/api/v1/admin/audit-log", headers=headers)
    assert audit_response.status_code == 200
    actions = [entry["action"] for entry in audit_response.json()["data"]]
    assert actions.count("granted") >= 1
    assert actions.count("revoked") >= 1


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
            "/api/v1/admin/rag-settings", json={"reranker_provider_id": None}, headers=headers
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

    # Explicit null clears the (nullable) reranker_provider_id, disabling
    # reranking - distinct from simply omitting the field, which leaves it
    # unchanged. See rag_settings.update_runtime_settings()'s docstring.
    patch_response = client.patch(
        "/api/v1/admin/rag-settings", json={"reranker_provider_id": None}, headers=headers
    )
    assert patch_response.status_code == 200
    assert patch_response.json()["data"]["reranker_provider"] is None
    assert patch_response.json()["data"]["warning"] is None

    confirm_response = client.get("/api/v1/admin/rag-settings", headers=headers)
    assert confirm_response.json()["data"]["reranker_provider"] is None


async def test_omitting_a_field_leaves_it_unchanged_but_explicit_null_clears_it() -> None:
    await load_runtime_settings()
    client = TestClient(app)
    admin_token = _register_and_login(client, "admin-omit@example.com")
    await _promote_to_admin("admin-omit@example.com")
    headers = {"Authorization": f"Bearer {admin_token}"}

    # Change something else, without mentioning reranker_provider_id at all.
    response = client.patch(
        "/api/v1/admin/rag-settings", json={"top_k": 8}, headers=headers
    )
    assert response.status_code == 200
    assert response.json()["data"]["reranker_provider"] == "cross_encoder"
    assert response.json()["data"]["rag_top_k"] == 8


async def test_patching_embedding_provider_returns_a_reingestion_warning() -> None:
    await load_runtime_settings()
    client = TestClient(app)
    admin_token = _register_and_login(client, "admin-embed@example.com")
    await _promote_to_admin("admin-embed@example.com")
    headers = {"Authorization": f"Bearer {admin_token}"}

    st_provider = next(p for p in await list_model_providers("embedding") if p.provider == "sentence_transformers")

    response = client.patch(
        "/api/v1/admin/rag-settings",
        json={"embedding_provider_id": st_provider.id},
        headers=headers,
    )

    assert response.status_code == 200
    assert "rebuild the index" in response.json()["data"]["warning"]
    assert response.json()["data"]["embedding_provider"] == "sentence_transformers"


async def test_patching_rag_settings_with_an_invalid_value_returns_400() -> None:
    await load_runtime_settings()
    client = TestClient(app)
    admin_token = _register_and_login(client, "admin-invalid@example.com")
    await _promote_to_admin("admin-invalid@example.com")
    headers = {"Authorization": f"Bearer {admin_token}"}

    response = client.patch(
        "/api/v1/admin/rag-settings", json={"search_type": "made-up"}, headers=headers
    )

    assert response.status_code == 400


async def test_patching_rag_settings_rejects_null_for_a_non_nullable_field() -> None:
    await load_runtime_settings()
    client = TestClient(app)
    admin_token = _register_and_login(client, "admin-nonnull@example.com")
    await _promote_to_admin("admin-nonnull@example.com")
    headers = {"Authorization": f"Bearer {admin_token}"}

    response = client.patch(
        "/api/v1/admin/rag-settings", json={"search_type": None}, headers=headers
    )

    assert response.status_code == 400


async def test_normal_user_cannot_access_prompt_templates() -> None:
    await load_runtime_settings()
    client = TestClient(app)
    token = _register_and_login(client, "normal-prompt-user@example.com")
    headers = {"Authorization": f"Bearer {token}"}

    assert client.get("/api/v1/admin/prompt-templates", headers=headers).status_code == 403
    assert (
        client.post(
            "/api/v1/admin/prompt-templates",
            json={"role": "system", "name": "Test", "content": "Be helpful."},
            headers=headers,
        ).status_code
        == 403
    )


async def test_admin_can_create_and_list_prompt_templates_and_activate_one() -> None:
    await load_runtime_settings()
    client = TestClient(app)
    admin_token = _register_and_login(client, "admin-prompt@example.com")
    await _promote_to_admin("admin-prompt@example.com")
    headers = {"Authorization": f"Bearer {admin_token}"}

    create_response = client.post(
        "/api/v1/admin/prompt-templates",
        json={"role": "system", "name": "Support Assistant", "content": "Be concise and cite sources."},
        headers=headers,
    )
    assert create_response.status_code == 200
    template = create_response.json()["data"]
    assert template["version"] == 1
    assert template["role"] == "system"

    list_response = client.get("/api/v1/admin/prompt-templates?role=system", headers=headers)
    assert list_response.status_code == 200
    assert any(t["id"] == template["id"] for t in list_response.json()["data"])

    activate_response = client.patch(
        "/api/v1/admin/rag-settings",
        json={"system_prompt_id": template["id"]},
        headers=headers,
    )
    assert activate_response.status_code == 200
    assert activate_response.json()["data"]["system_prompt"] == "Be concise and cite sources."
    assert activate_response.json()["data"]["system_prompt_id"] == template["id"]


async def test_creating_a_prompt_template_with_an_invalid_role_returns_400() -> None:
    await load_runtime_settings()
    client = TestClient(app)
    admin_token = _register_and_login(client, "admin-prompt-invalid@example.com")
    await _promote_to_admin("admin-prompt-invalid@example.com")
    headers = {"Authorization": f"Bearer {admin_token}"}

    response = client.post(
        "/api/v1/admin/prompt-templates",
        json={"role": "made-up", "name": "Test", "content": "content"},
        headers=headers,
    )

    assert response.status_code == 400


async def test_normal_user_cannot_manage_model_providers() -> None:
    await load_runtime_settings()
    client = TestClient(app)
    token = _register_and_login(client, "normal-provider-user@example.com")
    headers = {"Authorization": f"Bearer {token}"}

    assert (
        client.post(
            "/api/v1/admin/model-providers",
            json={"kind": "llm", "provider": "ollama", "model_name": "qwen3-vl:8b"},
            headers=headers,
        ).status_code
        == 403
    )


async def test_admin_can_create_update_and_delete_a_model_provider() -> None:
    await load_runtime_settings()
    client = TestClient(app)
    admin_token = _register_and_login(client, "admin-provider@example.com")
    await _promote_to_admin("admin-provider@example.com")
    headers = {"Authorization": f"Bearer {admin_token}"}

    create_response = client.post(
        "/api/v1/admin/model-providers",
        json={
            "kind": "llm",
            "provider": "ollama",
            "model_name": "qwen3-vl:8b",
            "base_url": "http://gpu-box:11434",
        },
        headers=headers,
    )
    assert create_response.status_code == 200
    provider = create_response.json()["data"]
    assert provider["base_url"] == "http://gpu-box:11434"
    assert provider["is_active"] is True

    update_response = client.patch(
        f"/api/v1/admin/model-providers/{provider['id']}",
        json={"display_name": "Qwen3-VL (remote GPU)"},
        headers=headers,
    )
    assert update_response.status_code == 200
    assert update_response.json()["data"]["display_name"] == "Qwen3-VL (remote GPU)"

    deactivate_response = client.patch(
        f"/api/v1/admin/model-providers/{provider['id']}",
        json={"is_active": False},
        headers=headers,
    )
    assert deactivate_response.status_code == 200
    assert deactivate_response.json()["data"]["is_active"] is False

    list_response = client.get("/api/v1/admin/model-providers?active_only=false", headers=headers)
    assert any(p["id"] == provider["id"] for p in list_response.json()["data"])

    delete_response = client.delete(f"/api/v1/admin/model-providers/{provider['id']}", headers=headers)
    assert delete_response.status_code == 200

    list_after_delete = client.get("/api/v1/admin/model-providers?active_only=false", headers=headers)
    assert all(p["id"] != provider["id"] for p in list_after_delete.json()["data"])


async def test_creating_a_model_provider_with_an_invalid_provider_for_its_kind_returns_400() -> None:
    await load_runtime_settings()
    client = TestClient(app)
    admin_token = _register_and_login(client, "admin-provider-invalid@example.com")
    await _promote_to_admin("admin-provider-invalid@example.com")
    headers = {"Authorization": f"Bearer {admin_token}"}

    response = client.post(
        "/api/v1/admin/model-providers",
        json={"kind": "llm", "provider": "sentence_transformers", "model_name": "x"},
        headers=headers,
    )

    assert response.status_code == 400


async def test_deleting_a_referenced_model_provider_returns_409() -> None:
    await load_runtime_settings()
    client = TestClient(app)
    admin_token = _register_and_login(client, "admin-provider-inuse@example.com")
    await _promote_to_admin("admin-provider-inuse@example.com")
    headers = {"Authorization": f"Bearer {admin_token}"}

    active_llm = next(p for p in await list_model_providers("llm") if p.provider == "ollama")

    response = client.delete(f"/api/v1/admin/model-providers/{active_llm.id}", headers=headers)

    assert response.status_code == 409


async def test_normal_user_cannot_access_rebuild_index() -> None:
    await load_runtime_settings()
    client = TestClient(app)
    token = _register_and_login(client, "normal-rebuild-user@example.com")
    headers = {"Authorization": f"Bearer {token}"}

    assert client.get("/api/v1/admin/rag-settings/rebuild-index", headers=headers).status_code == 403
    assert client.post("/api/v1/admin/rag-settings/rebuild-index", headers=headers).status_code == 403


async def test_admin_can_start_and_check_rebuild_index_status() -> None:
    await load_runtime_settings()
    client = TestClient(app)
    admin_token = _register_and_login(client, "admin-rebuild@example.com")
    await _promote_to_admin("admin-rebuild@example.com")
    headers = {"Authorization": f"Bearer {admin_token}"}

    idle_response = client.get("/api/v1/admin/rag-settings/rebuild-index", headers=headers)
    assert idle_response.status_code == 200
    assert idle_response.json()["data"]["status"] == "idle"

    # The job itself is covered in test_reindex.py; here it must not run.
    with patch("app.services.reindex._run_rebuild", AsyncMock()):
        start_response = client.post("/api/v1/admin/rag-settings/rebuild-index", headers=headers)
    assert start_response.status_code == 200
    started = start_response.json()["data"]
    assert started["status"] == "running"
    # No documents exist for this admin's workspace, so the job has nothing
    # to process - just confirm the job actually started.
    assert started["total"] == 0
    assert started["started_at"] is not None


async def test_admin_cannot_start_a_second_rebuild_while_one_is_running() -> None:
    await load_runtime_settings()
    client = TestClient(app)
    admin_token = _register_and_login(client, "admin-rebuild-concurrent@example.com")
    await _promote_to_admin("admin-rebuild-concurrent@example.com")
    headers = {"Authorization": f"Bearer {admin_token}"}

    import app.services.reindex as reindex_module

    reindex_module._job["status"] = "running"
    try:
        response = client.post("/api/v1/admin/rag-settings/rebuild-index", headers=headers)
        assert response.status_code == 409
    finally:
        reindex_module._job["status"] = "idle"


async def test_any_authenticated_user_can_read_the_role_catalog_but_not_mutate_it() -> None:
    # Listing roles/permissions is unprivileged read-only - a plain workspace
    # owner needs it to see assignable workspace roles without holding
    # platform.roles.manage. Only create/delete/edit-permissions is gated.
    client = TestClient(app)
    token = _register_and_login(client, "normal-role-user@example.com")
    headers = {"Authorization": f"Bearer {token}"}

    assert client.get("/api/v1/admin/permissions", headers=headers).status_code == 200
    assert client.get("/api/v1/admin/roles", headers=headers).status_code == 200
    assert (
        client.post(
            "/api/v1/admin/roles",
            json={"name": "custom", "scope": "workspace", "permissions": []},
            headers=headers,
        ).status_code
        == 403
    )

    some_role_id = client.get("/api/v1/admin/roles", headers=headers).json()["data"][0]["id"]
    assert client.delete(f"/api/v1/admin/roles/{some_role_id}", headers=headers).status_code == 403
    assert (
        client.patch(
            f"/api/v1/admin/roles/{some_role_id}/permissions",
            json={"permission": "workspace.manage", "grant": True},
            headers=headers,
        ).status_code
        == 403
    )


async def test_admin_can_list_permissions_and_seeded_roles() -> None:
    client = TestClient(app)
    admin_token = _register_and_login(client, "role-lister@example.com")
    await _promote_to_admin("role-lister@example.com")
    headers = {"Authorization": f"Bearer {admin_token}"}

    permissions_response = client.get("/api/v1/admin/permissions", headers=headers)
    assert permissions_response.status_code == 200
    permission_keys = {p["key"] for p in permissions_response.json()["data"]}
    assert "platform.roles.manage" in permission_keys
    assert "workspace.manage" in permission_keys

    roles_response = client.get("/api/v1/admin/roles", headers=headers)
    assert roles_response.status_code == 200
    roles_by_name = {r["name"]: r for r in roles_response.json()["data"]}
    assert roles_by_name["platform_admin"]["is_system"] is True
    assert "platform.roles.manage" in roles_by_name["platform_admin"]["permissions"]
    assert roles_by_name["workspace_member"]["permissions"] == []


async def test_admin_can_create_a_custom_role_and_grant_it_to_a_member() -> None:
    client = TestClient(app)
    admin_token = _register_and_login(client, "role-creator@example.com")
    _register_and_login(client, "role-recipient@example.com")
    await _promote_to_admin("role-creator@example.com")
    headers = {"Authorization": f"Bearer {admin_token}"}

    create_response = client.post(
        "/api/v1/admin/roles",
        json={
            "name": "workspace_document_deleter",
            "scope": "workspace",
            "permissions": ["workspace.documents.delete"],
        },
        headers=headers,
    )
    assert create_response.status_code == 200
    role = create_response.json()["data"]
    assert role["is_system"] is False
    assert role["permissions"] == ["workspace.documents.delete"]

    workspace_id = client.post(
        "/api/v1/workspaces", json={"name": "Custom Role Test"}, headers=headers
    ).json()["data"]["id"]
    client.post(
        f"/api/v1/workspaces/{workspace_id}/members",
        json={"email": "role-recipient@example.com"},
        headers=headers,
    )
    recipient_token = _register_and_login(client, "role-recipient@example.com")
    recipient_headers = {"Authorization": f"Bearer {recipient_token}"}
    recipient_id = client.get("/api/v1/auth/me", headers=recipient_headers).json()["data"]["id"]

    promote_response = client.patch(
        f"/api/v1/workspaces/{workspace_id}/members/{recipient_id}/role",
        json={"role": "workspace_document_deleter", "grant": True},
        headers=headers,
    )
    assert promote_response.status_code == 200

    members = client.get(f"/api/v1/workspaces/{workspace_id}/members", headers=headers).json()["data"]
    recipient_roles = next(m["roles"] for m in members if m["user_id"] == recipient_id)
    assert "workspace_document_deleter" in recipient_roles


async def test_admin_can_delete_both_seeded_and_custom_roles() -> None:
    # Full control over roles is intentional - deleting a seeded role isn't
    # blocked, unlike the earlier design. This is a deliberate tradeoff:
    # workspace/member creation is affected until the app next restarts and
    # re-seeds it.
    client = TestClient(app)
    admin_token = _register_and_login(client, "role-deleter@example.com")
    await _promote_to_admin("role-deleter@example.com")
    headers = {"Authorization": f"Bearer {admin_token}"}

    seeded_role_id = next(
        r["id"]
        for r in client.get("/api/v1/admin/roles", headers=headers).json()["data"]
        if r["name"] == "workspace_member"
    )
    assert client.delete(f"/api/v1/admin/roles/{seeded_role_id}", headers=headers).status_code == 200
    remaining_after_seeded_delete = {
        r["name"] for r in client.get("/api/v1/admin/roles", headers=headers).json()["data"]
    }
    assert "workspace_member" not in remaining_after_seeded_delete

    create_response = client.post(
        "/api/v1/admin/roles",
        json={"name": "throwaway_role", "scope": "workspace", "permissions": []},
        headers=headers,
    )
    custom_role_id = create_response.json()["data"]["id"]

    delete_response = client.delete(f"/api/v1/admin/roles/{custom_role_id}", headers=headers)
    assert delete_response.status_code == 200

    remaining_names = {r["name"] for r in client.get("/api/v1/admin/roles", headers=headers).json()["data"]}
    assert "throwaway_role" not in remaining_names


async def test_admin_can_toggle_a_permission_on_a_seeded_role() -> None:
    client = TestClient(app)
    admin_token = _register_and_login(client, "role-permission-editor@example.com")
    await _promote_to_admin("role-permission-editor@example.com")
    headers = {"Authorization": f"Bearer {admin_token}"}

    member_role_id = next(
        r["id"]
        for r in client.get("/api/v1/admin/roles", headers=headers).json()["data"]
        if r["name"] == "workspace_member"
    )

    grant_response = client.patch(
        f"/api/v1/admin/roles/{member_role_id}/permissions",
        json={"permission": "workspace.documents.delete", "grant": True},
        headers=headers,
    )
    assert grant_response.status_code == 200

    roles_after_grant = client.get("/api/v1/admin/roles", headers=headers).json()["data"]
    member_role = next(r for r in roles_after_grant if r["id"] == member_role_id)
    assert "workspace.documents.delete" in member_role["permissions"]

    revoke_response = client.patch(
        f"/api/v1/admin/roles/{member_role_id}/permissions",
        json={"permission": "workspace.documents.delete", "grant": False},
        headers=headers,
    )
    assert revoke_response.status_code == 200

    roles_after_revoke = client.get("/api/v1/admin/roles", headers=headers).json()["data"]
    member_role = next(r for r in roles_after_revoke if r["id"] == member_role_id)
    assert "workspace.documents.delete" not in member_role["permissions"]


async def test_normal_user_cannot_list_llm_calls() -> None:
    client = TestClient(app)
    token = _register_and_login(client, "normal-llm-calls-user@example.com")
    headers = {"Authorization": f"Bearer {token}"}

    assert client.get("/api/v1/admin/llm-calls", headers=headers).status_code == 403


async def test_admin_can_list_llm_calls() -> None:
    from app.services.llm_calls import record_llm_call

    await record_llm_call(
        call_type="llm",
        provider="ollama",
        model="llama3.2",
        prompt_text="hello",
        response_text="hi there",
        prompt_tokens=3,
        completion_tokens=2,
        latency_ms=42,
        success=True,
        error_message=None,
    )

    client = TestClient(app)
    admin_token = _register_and_login(client, "admin-llm-calls@example.com")
    await _promote_to_admin("admin-llm-calls@example.com")
    headers = {"Authorization": f"Bearer {admin_token}"}

    response = client.get("/api/v1/admin/llm-calls", headers=headers)
    assert response.status_code == 200
    entries = response.json()["data"]
    assert any(entry["provider"] == "ollama" and entry["model"] == "llama3.2" for entry in entries)
