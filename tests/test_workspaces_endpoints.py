from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock, call, patch

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.services.permissions import bootstrap_grant_platform_role

pytestmark = pytest.mark.usefixtures("test_db")


def _register_and_login(client: TestClient, email: str, password: str = "supersecret1") -> str:
    client.post("/api/v1/auth/register", json={"email": email, "password": password})
    login_response = client.post(
        "/api/v1/auth/login", data={"username": email, "password": password}
    )
    return login_response.json()["access_token"]  # type: ignore[no-any-return]


def test_owner_can_rename_and_delete_an_empty_workspace() -> None:
    client = TestClient(app)
    owner_token = _register_and_login(client, "ws-rename-owner@example.com")
    owner_headers = {"Authorization": f"Bearer {owner_token}"}

    workspace_id = client.post(
        "/api/v1/workspaces", json={"name": "Original Name"}, headers=owner_headers
    ).json()["data"]["id"]

    rename_response = client.patch(
        f"/api/v1/workspaces/{workspace_id}", json={"name": "New Name"}, headers=owner_headers
    )
    assert rename_response.status_code == 200
    assert rename_response.json()["data"]["name"] == "New Name"

    delete_response = client.delete(f"/api/v1/workspaces/{workspace_id}", headers=owner_headers)
    assert delete_response.status_code == 200

    remaining_ids = {w["id"] for w in client.get("/api/v1/workspaces", headers=owner_headers).json()["data"]}
    assert workspace_id not in remaining_ids

    # A deleted workspace's membership no longer grants access to anything.
    assert (
        client.get(f"/api/v1/workspaces/{workspace_id}/members", headers=owner_headers).status_code
        == 404
    )


def test_non_owner_cannot_rename_or_delete_a_workspace() -> None:
    client = TestClient(app)
    owner_token = _register_and_login(client, "ws-perm-owner@example.com")
    _register_and_login(client, "ws-perm-member@example.com")
    owner_headers = {"Authorization": f"Bearer {owner_token}"}

    workspace_id = client.post(
        "/api/v1/workspaces", json={"name": "Guarded"}, headers=owner_headers
    ).json()["data"]["id"]
    client.post(
        f"/api/v1/workspaces/{workspace_id}/members",
        json={"email": "ws-perm-member@example.com"},
        headers=owner_headers,
    )
    member_token = _register_and_login(client, "ws-perm-member@example.com")
    member_headers = {"Authorization": f"Bearer {member_token}"}

    assert (
        client.patch(
            f"/api/v1/workspaces/{workspace_id}", json={"name": "Hijacked"}, headers=member_headers
        ).status_code
        == 403
    )
    assert client.delete(f"/api/v1/workspaces/{workspace_id}", headers=member_headers).status_code == 403


def test_deleting_a_workspace_cascades_to_its_conversations_and_documents() -> None:
    client = TestClient(app)
    owner_token = _register_and_login(client, "cascade-owner@example.com")
    owner_headers = {"Authorization": f"Bearer {owner_token}"}
    workspace_id = client.post(
        "/api/v1/workspaces", json={"name": "Cascade Test"}, headers=owner_headers
    ).json()["data"]["id"]

    conversation_id = client.post(
        "/api/v1/conversations", json={"workspace_id": workspace_id}, headers=owner_headers
    ).json()["data"]["id"]
    upload = client.post(
        "/api/v1/pdfs/presign",
        json={"workspace_id": workspace_id, "file_names": ["cascade.pdf"]},
        headers=owner_headers,
    ).json()["data"][0]

    fake_storage = MagicMock()
    fake_storage.delete_object = AsyncMock()
    fake_vector_store = MagicMock()
    fake_vector_store.delete_chunks_for_document = AsyncMock()

    with (
        patch("app.services.documents.get_storage", return_value=fake_storage),
        patch("app.services.documents.get_vector_store", return_value=fake_vector_store),
    ):
        response = client.delete(f"/api/v1/workspaces/{workspace_id}", headers=owner_headers)

    assert response.status_code == 200
    assert fake_storage.delete_object.await_count == 2  # PDF + parsed key
    assert fake_vector_store.delete_chunks_for_document.await_args_list == [call(upload["document_id"])] * 2

    assert client.get(f"/api/v1/conversations/{conversation_id}", headers=owner_headers).status_code == 404
    assert client.get(f"/api/v1/pdfs/{upload['document_id']}", headers=owner_headers).status_code == 404


def test_registration_auto_creates_a_personal_workspace() -> None:
    client = TestClient(app)
    token = _register_and_login(client, "new-user@example.com")
    headers = {"Authorization": f"Bearer {token}"}

    response = client.get("/api/v1/workspaces", headers=headers)
    assert response.status_code == 200
    workspaces = response.json()["data"]
    assert len(workspaces) == 1
    assert workspaces[0]["name"] == "Personal"


def test_owner_can_add_and_remove_members_but_a_member_cannot() -> None:
    client = TestClient(app)
    owner_token = _register_and_login(client, "workspace-owner@example.com")
    _register_and_login(client, "teammate@example.com")
    _register_and_login(client, "outsider@example.com")
    owner_headers = {"Authorization": f"Bearer {owner_token}"}

    create_response = client.post(
        "/api/v1/workspaces", json={"name": "Team Workspace"}, headers=owner_headers
    )
    team_workspace_id = create_response.json()["data"]["id"]

    add_response = client.post(
        f"/api/v1/workspaces/{team_workspace_id}/members",
        json={"email": "teammate@example.com"},
        headers=owner_headers,
    )
    assert add_response.status_code == 200
    assert add_response.json()["data"]["roles"] == ["workspace_member"]

    members_response = client.get(
        f"/api/v1/workspaces/{team_workspace_id}/members", headers=owner_headers
    )
    emails = {member["email"] for member in members_response.json()["data"]}
    assert emails == {"workspace-owner@example.com", "teammate@example.com"}

    # A non-owner member cannot add further members.
    teammate_token = _register_and_login(client, "teammate@example.com")
    teammate_headers = {"Authorization": f"Bearer {teammate_token}"}
    forbidden_add = client.post(
        f"/api/v1/workspaces/{team_workspace_id}/members",
        json={"email": "outsider@example.com"},
        headers=teammate_headers,
    )
    assert forbidden_add.status_code == 403

    # The owner can remove the teammate.
    owner_user_id = client.get("/api/v1/auth/me", headers=owner_headers).json()["data"]["id"]
    teammate_user_id = client.get("/api/v1/auth/me", headers=teammate_headers).json()["data"]["id"]
    remove_response = client.delete(
        f"/api/v1/workspaces/{team_workspace_id}/members/{teammate_user_id}", headers=owner_headers
    )
    assert remove_response.status_code == 200

    remaining = client.get(
        f"/api/v1/workspaces/{team_workspace_id}/members", headers=owner_headers
    ).json()["data"]
    assert {m["email"] for m in remaining} == {"workspace-owner@example.com"}
    assert owner_user_id != teammate_user_id


def test_the_last_owner_cannot_remove_themselves_from_a_workspace() -> None:
    client = TestClient(app)
    owner_token = _register_and_login(client, "sole-owner@example.com")
    owner_headers = {"Authorization": f"Bearer {owner_token}"}

    workspace_id = client.post(
        "/api/v1/workspaces", json={"name": "Solo Workspace"}, headers=owner_headers
    ).json()["data"]["id"]
    owner_user_id = client.get("/api/v1/auth/me", headers=owner_headers).json()["data"]["id"]

    response = client.delete(
        f"/api/v1/workspaces/{workspace_id}/members/{owner_user_id}", headers=owner_headers
    )

    assert response.status_code == 409
    remaining = client.get(f"/api/v1/workspaces/{workspace_id}/members", headers=owner_headers).json()[
        "data"
    ]
    assert len(remaining) == 1


async def test_an_owner_can_remove_themselves_when_a_co_owner_remains() -> None:
    # workspace_owner is rank 0, so a second one can't be granted through the
    # normal API even by an existing owner (see the rank-0 test below) -
    # bootstrap_grant_workspace_role() is the sanctioned escape hatch for
    # setting up a co-owner directly, same pattern as the platform-role
    # bootstrap tests in this file.
    from app.services.permissions import bootstrap_grant_workspace_role
    from app.services.workspaces import get_membership

    client = TestClient(app)
    owner_token = _register_and_login(client, "co-owner-a@example.com")
    _register_and_login(client, "co-owner-b@example.com")
    owner_headers = {"Authorization": f"Bearer {owner_token}"}

    workspace_id = client.post(
        "/api/v1/workspaces", json={"name": "Co-owned Workspace"}, headers=owner_headers
    ).json()["data"]["id"]
    client.post(
        f"/api/v1/workspaces/{workspace_id}/members",
        json={"email": "co-owner-b@example.com"},
        headers=owner_headers,
    )
    co_owner_token = _register_and_login(client, "co-owner-b@example.com")
    co_owner_user_id = client.get(
        "/api/v1/auth/me", headers={"Authorization": f"Bearer {co_owner_token}"}
    ).json()["data"]["id"]

    membership = await get_membership(workspace_id, co_owner_user_id)
    assert membership is not None
    await bootstrap_grant_workspace_role(
        membership.id, co_owner_user_id, workspace_id, "workspace_owner"
    )

    owner_user_id = client.get("/api/v1/auth/me", headers=owner_headers).json()["data"]["id"]
    response = client.delete(
        f"/api/v1/workspaces/{workspace_id}/members/{owner_user_id}", headers=owner_headers
    )

    assert response.status_code == 200


async def test_owner_cannot_grant_workspace_owner_to_a_member_but_can_grant_a_custom_role() -> None:
    # workspace_owner is rank 0 - under the strict rank rule, even the
    # current owner can't grant it to anyone else via the API ("a role at
    # your own rank"); bootstrap_grant_workspace_role() is the sanctioned
    # out-of-band escape hatch for that. A custom role ranked below the
    # owner (the default for admin-created roles)
    # works normally through the same endpoint.
    client = TestClient(app)
    owner_token = _register_and_login(client, "promote-owner@example.com")
    _register_and_login(client, "promote-teammate@example.com")
    owner_headers = {"Authorization": f"Bearer {owner_token}"}

    workspace_id = client.post(
        "/api/v1/workspaces", json={"name": "Promotion Test"}, headers=owner_headers
    ).json()["data"]["id"]
    client.post(
        f"/api/v1/workspaces/{workspace_id}/members",
        json={"email": "promote-teammate@example.com"},
        headers=owner_headers,
    )
    teammate_token = _register_and_login(client, "promote-teammate@example.com")
    teammate_headers = {"Authorization": f"Bearer {teammate_token}"}
    teammate_id = client.get("/api/v1/auth/me", headers=teammate_headers).json()["data"]["id"]

    # Not yet an owner - can't add members.
    forbidden = client.post(
        f"/api/v1/workspaces/{workspace_id}/members",
        json={"email": "promote-owner@example.com"},
        headers=teammate_headers,
    )
    assert forbidden.status_code == 403

    denied_response = client.patch(
        f"/api/v1/workspaces/{workspace_id}/members/{teammate_id}/role",
        json={"role": "workspace_owner", "grant": True},
        headers=owner_headers,
    )
    assert denied_response.status_code == 403

    # The owner is also given platform.roles.manage to create a custom
    # workspace-scoped role (any rank > 0 works with a normal grant). JWTs
    # don't encode roles - permissions are looked up fresh per request, so
    # the existing token picks this up without re-logging in.
    owner_id = client.get("/api/v1/auth/me", headers=owner_headers).json()["data"]["id"]
    await bootstrap_grant_platform_role(owner_id, "platform_admin")
    client.post(
        "/api/v1/admin/roles",
        json={"name": "co_manager", "scope": "workspace", "rank": 50, "permissions": []},
        headers=owner_headers,
    )

    promote_response = client.patch(
        f"/api/v1/workspaces/{workspace_id}/members/{teammate_id}/role",
        json={"role": "co_manager", "grant": True},
        headers=owner_headers,
    )
    assert promote_response.status_code == 200

    members = client.get(
        f"/api/v1/workspaces/{workspace_id}/members", headers=owner_headers
    ).json()["data"]
    teammate_roles = next(m["roles"] for m in members if m["user_id"] == teammate_id)
    assert "co_manager" in teammate_roles


def test_non_member_gets_404_not_403_for_a_workspaces_members() -> None:
    client = TestClient(app)
    owner_token = _register_and_login(client, "solo-owner@example.com")
    outsider_token = _register_and_login(client, "not-invited@example.com")
    owner_headers = {"Authorization": f"Bearer {owner_token}"}
    outsider_headers = {"Authorization": f"Bearer {outsider_token}"}

    workspace_id = client.get("/api/v1/workspaces", headers=owner_headers).json()["data"][0]["id"]

    response = client.get(f"/api/v1/workspaces/{workspace_id}/members", headers=outsider_headers)
    assert response.status_code == 404
