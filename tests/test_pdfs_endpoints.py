from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app.main import app

pytestmark = pytest.mark.usefixtures("test_db")


def _register_and_login(client: TestClient, email: str, password: str = "supersecret1") -> str:
    client.post("/api/v1/auth/register", json={"email": email, "password": password})
    login_response = client.post(
        "/api/v1/auth/login", data={"username": email, "password": password}
    )
    return login_response.json()["access_token"]  # type: ignore[no-any-return]


def _personal_workspace_id(client: TestClient, headers: dict[str, str]) -> str:
    response = client.get("/api/v1/workspaces", headers=headers)
    return response.json()["data"][0]["id"]  # type: ignore[no-any-return]


def test_list_pdfs_returns_only_the_caller_workspace_documents() -> None:
    client = TestClient(app)
    token_a = _register_and_login(client, "doc-owner-a@example.com")
    token_b = _register_and_login(client, "doc-owner-b@example.com")
    headers_a = {"Authorization": f"Bearer {token_a}"}
    headers_b = {"Authorization": f"Bearer {token_b}"}
    workspace_a = _personal_workspace_id(client, headers_a)
    workspace_b = _personal_workspace_id(client, headers_b)

    client.post(
        "/api/v1/pdfs/presign",
        json={"workspace_id": workspace_a, "file_names": ["a.pdf", "b.pdf"]},
        headers=headers_a,
    )
    client.post(
        "/api/v1/pdfs/presign",
        json={"workspace_id": workspace_b, "file_names": ["c.pdf"]},
        headers=headers_b,
    )

    response_a = client.get("/api/v1/pdfs", params={"workspace_id": workspace_a}, headers=headers_a)
    assert response_a.status_code == 200
    filenames_a = {doc["original_filename"] for doc in response_a.json()["data"]}
    assert filenames_a == {"a.pdf", "b.pdf"}

    response_b = client.get("/api/v1/pdfs", params={"workspace_id": workspace_b}, headers=headers_b)
    assert response_b.status_code == 200
    filenames_b = {doc["original_filename"] for doc in response_b.json()["data"]}
    assert filenames_b == {"c.pdf"}


def test_list_pdfs_requires_authentication() -> None:
    client = TestClient(app)
    response = client.get("/api/v1/pdfs", params={"workspace_id": "does-not-matter"})
    assert response.status_code == 401


def test_non_member_cannot_list_or_presign_into_a_workspace() -> None:
    client = TestClient(app)
    token_a = _register_and_login(client, "owner-a@example.com")
    token_b = _register_and_login(client, "outsider-b@example.com")
    headers_a = {"Authorization": f"Bearer {token_a}"}
    headers_b = {"Authorization": f"Bearer {token_b}"}
    workspace_a = _personal_workspace_id(client, headers_a)

    list_response = client.get(
        "/api/v1/pdfs", params={"workspace_id": workspace_a}, headers=headers_b
    )
    assert list_response.status_code == 404

    presign_response = client.post(
        "/api/v1/pdfs/presign",
        json={"workspace_id": workspace_a, "file_names": ["intruder.pdf"]},
        headers=headers_b,
    )
    assert presign_response.status_code == 404


def test_conversation_scoped_upload_is_not_visible_workspace_wide() -> None:
    client = TestClient(app)
    token = _register_and_login(client, "chat-uploader@example.com")
    headers = {"Authorization": f"Bearer {token}"}
    workspace_id = _personal_workspace_id(client, headers)

    conversation = client.post(
        "/api/v1/conversations", json={"workspace_id": workspace_id}, headers=headers
    ).json()["data"]

    client.post(
        f"/api/v1/conversations/{conversation['id']}/pdfs/presign",
        json={"file_names": ["private.pdf"]},
        headers=headers,
    )

    workspace_docs = client.get(
        "/api/v1/pdfs", params={"workspace_id": workspace_id}, headers=headers
    ).json()["data"]
    assert "private.pdf" not in {doc["original_filename"] for doc in workspace_docs}

    conversation_docs = client.get(
        f"/api/v1/conversations/{conversation['id']}/pdfs", headers=headers
    ).json()["data"]
    assert {doc["original_filename"] for doc in conversation_docs} == {"private.pdf"}
