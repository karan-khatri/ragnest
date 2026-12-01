from __future__ import annotations

from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock, MagicMock, call, patch

import pytest
from fastapi.testclient import TestClient

from app.main import app

pytestmark = pytest.mark.usefixtures("test_db")


def _mock_document_deletion_infra():
    """delete_document() (services/documents.py) purges the real S3 object
    and Weaviate vectors - mocked here so endpoint tests don't need LocalStack
    or a live Weaviate connection, matching test_pdf_worker.py's pattern."""
    fake_storage = MagicMock()
    fake_storage.delete_object = AsyncMock()
    fake_vector_store = MagicMock()
    fake_vector_store.delete_chunks_for_document = AsyncMock()
    return (
        patch("app.services.documents.get_storage", return_value=fake_storage),
        patch("app.services.documents.get_vector_store", return_value=fake_vector_store),
        fake_storage,
        fake_vector_store,
    )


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


def test_uploader_can_delete_their_own_document() -> None:
    client = TestClient(app)
    token = _register_and_login(client, "deleter@example.com")
    headers = {"Authorization": f"Bearer {token}"}
    workspace_id = _personal_workspace_id(client, headers)

    upload = client.post(
        "/api/v1/pdfs/presign",
        json={"workspace_id": workspace_id, "file_names": ["delete-me.pdf"]},
        headers=headers,
    ).json()["data"][0]
    document_id = upload["document_id"]

    patch_storage, patch_vector_store, fake_storage, fake_vector_store = _mock_document_deletion_infra()
    with patch_storage, patch_vector_store:
        response = client.delete(f"/api/v1/pdfs/{document_id}", headers=headers)

    assert response.status_code == 200
    # The PDF itself, plus the parsed-JSON key (a no-op for non-Docling docs).
    deleted_keys = [call.args[0] for call in fake_storage.delete_object.await_args_list]
    assert len(deleted_keys) == 2 and deleted_keys[1].startswith("parsed/")
    # Chunks are removed before the document is marked deleted, and again after.
    assert fake_vector_store.delete_chunks_for_document.await_args_list == [call(document_id)] * 2

    listing = client.get(
        "/api/v1/pdfs", params={"workspace_id": workspace_id}, headers=headers
    ).json()["data"]
    assert document_id not in {doc["id"] for doc in listing}

    status_response = client.get(f"/api/v1/pdfs/{document_id}", headers=headers)
    assert status_response.status_code == 404


def test_deleting_a_document_is_idempotent() -> None:
    client = TestClient(app)
    token = _register_and_login(client, "double-deleter@example.com")
    headers = {"Authorization": f"Bearer {token}"}
    workspace_id = _personal_workspace_id(client, headers)

    upload = client.post(
        "/api/v1/pdfs/presign",
        json={"workspace_id": workspace_id, "file_names": ["once.pdf"]},
        headers=headers,
    ).json()["data"][0]
    document_id = upload["document_id"]

    patch_storage, patch_vector_store, fake_storage, _ = _mock_document_deletion_infra()
    with patch_storage, patch_vector_store:
        first = client.delete(f"/api/v1/pdfs/{document_id}", headers=headers)
        # A second delete of an already-deleted (now 404) document is a
        # not-found, not a 500 - and must not attempt to purge storage again.
        second = client.delete(f"/api/v1/pdfs/{document_id}", headers=headers)

    assert first.status_code == 200
    assert second.status_code == 404
    assert fake_storage.delete_object.await_count == 2  # PDF + parsed key, once each


def test_non_uploader_without_delete_permission_cannot_delete_a_shared_document() -> None:
    client = TestClient(app)
    owner_token = _register_and_login(client, "shared-doc-owner@example.com")
    _register_and_login(client, "shared-doc-member@example.com")
    owner_headers = {"Authorization": f"Bearer {owner_token}"}

    team_workspace_id = client.post(
        "/api/v1/workspaces", json={"name": "Shared Docs"}, headers=owner_headers
    ).json()["data"]["id"]
    client.post(
        f"/api/v1/workspaces/{team_workspace_id}/members",
        json={"email": "shared-doc-member@example.com"},
        headers=owner_headers,
    )
    upload = client.post(
        "/api/v1/pdfs/presign",
        json={"workspace_id": team_workspace_id, "file_names": ["owners.pdf"]},
        headers=owner_headers,
    ).json()["data"][0]

    member_token = _register_and_login(client, "shared-doc-member@example.com")
    member_headers = {"Authorization": f"Bearer {member_token}"}

    forbidden = client.delete(f"/api/v1/pdfs/{upload['document_id']}", headers=member_headers)
    assert forbidden.status_code == 403


def _presign_docling_upload(client: TestClient, headers: dict[str, str], workspace_id: str, parser: str) -> str:
    return client.post(
        "/api/v1/pdfs/presign",
        json={"workspace_id": workspace_id, "file_names": ["book.pdf"], "parser": parser},
        headers=headers,
    ).json()["data"][0]["document_id"]


async def test_parsed_presign_for_an_awaiting_docling_document() -> None:
    from app.services.documents import update_status

    client = TestClient(app)
    token = _register_and_login(client, "docling-owner@example.com")
    headers = {"Authorization": f"Bearer {token}"}
    workspace_id = _personal_workspace_id(client, headers)
    document_id = _presign_docling_upload(client, headers, workspace_id, "docling")
    assert client.get(f"/api/v1/pdfs/{document_id}", headers=headers).json()["data"]["parser"] == "docling"

    # Still "pending": allowed, because the upload dialog sends the ZIP straight
    # after the PDF, before the worker has seen either.
    early = client.post(f"/api/v1/pdfs/{document_id}/parsed/presign", headers=headers)
    assert early.status_code == 200

    # Mid-processing: not allowed.
    await update_status(document_id, "processing")
    busy = client.post(f"/api/v1/pdfs/{document_id}/parsed/presign", headers=headers)
    assert busy.status_code == 409

    await update_status(document_id, "awaiting_parse")
    response = client.post(f"/api/v1/pdfs/{document_id}/parsed/presign", headers=headers)

    assert response.status_code == 200
    fields = response.json()["data"]["upload_fields"]
    assert fields["key"] == f"parsed/{document_id}/parts.zip"


async def test_parsed_presign_rejected_for_a_pymupdf_document_and_for_strangers() -> None:
    from app.services.documents import update_status

    client = TestClient(app)
    token = _register_and_login(client, "parsed-owner@example.com")
    headers = {"Authorization": f"Bearer {token}"}
    workspace_id = _personal_workspace_id(client, headers)
    plain_id = _presign_docling_upload(client, headers, workspace_id, "pymupdf")
    await update_status(plain_id, "awaiting_parse")
    assert client.post(f"/api/v1/pdfs/{plain_id}/parsed/presign", headers=headers).status_code == 400

    docling_id = _presign_docling_upload(client, headers, workspace_id, "docling")
    await update_status(docling_id, "awaiting_parse")
    other = _register_and_login(client, "parsed-stranger@example.com")
    other_headers = {"Authorization": f"Bearer {other}"}
    assert client.post(f"/api/v1/pdfs/{docling_id}/parsed/presign", headers=other_headers).status_code == 404


async def test_listing_says_when_a_parsed_zip_is_waiting_to_be_processed() -> None:
    """The page has to know after a refresh, while the status still reads
    "awaiting_parse" because the worker is busy."""
    from app.services.documents import update_status

    client = TestClient(app)
    token = _register_and_login(client, "waiting-zip@example.com")
    headers = {"Authorization": f"Bearer {token}"}
    workspace_id = _personal_workspace_id(client, headers)
    document_id = _presign_docling_upload(client, headers, workspace_id, "docling")
    await update_status(document_id, "awaiting_parse")

    storage = MagicMock()
    storage.object_modified_at = AsyncMock(return_value=None)

    def flags() -> list[bool]:
        single = client.get(f"/api/v1/pdfs/{document_id}", headers=headers).json()["data"]
        listed = client.get("/api/v1/pdfs", params={"workspace_id": workspace_id}, headers=headers)
        return [single["parsed_upload_pending"], listed.json()["data"][0]["parsed_upload_pending"]]

    with patch("app.services.documents.get_storage", return_value=storage):
        assert flags() == [False, False]

        storage.object_modified_at.return_value = datetime.now(UTC)
        assert flags() == [True, True]
        storage.object_modified_at.assert_awaited_with(f"parsed/{document_id}/parts.zip")

        # Processing that ZIP failed: it is no longer waiting, so offer a retry...
        await update_status(document_id, "failed", error_message="broken zip")
        storage.object_modified_at.return_value = datetime.now(UTC) - timedelta(minutes=1)
        assert flags() == [False, False]
        # ...until a newer one arrives.
        storage.object_modified_at.return_value = datetime.now(UTC) + timedelta(minutes=1)
        assert flags() == [True, True]

        await update_status(document_id, "completed")
        assert flags() == [False, False]

        # Storage being down must not break the listing.
        await update_status(document_id, "awaiting_parse")
        storage.object_modified_at.side_effect = ConnectionError("storage is down")
        assert flags() == [False, False]


def _file_storage() -> MagicMock:
    storage = MagicMock()
    storage.object_modified_at = AsyncMock(return_value=datetime.now(UTC))
    storage.presign_get = MagicMock(return_value="http://files.local/signed")
    return storage


def _presign_one(client: TestClient, headers: dict[str, str], url: str, body: dict) -> str:
    return client.post(url, json=body, headers=headers).json()["data"][0]["document_id"]


def test_a_workspace_member_gets_a_link_to_read_a_document_and_a_stranger_does_not() -> None:
    client = TestClient(app)
    owner = {"Authorization": f"Bearer {_register_and_login(client, 'reader-owner@example.com')}"}
    stranger = {"Authorization": f"Bearer {_register_and_login(client, 'reader-stranger@example.com')}"}
    workspace_id = _personal_workspace_id(client, owner)
    document_id = _presign_one(
        client, owner, "/api/v1/pdfs/presign", {"workspace_id": workspace_id, "file_names": ["read.pdf"]}
    )
    storage = _file_storage()

    with patch("app.api.v1.endpoints.pdfs.get_storage", return_value=storage):
        response = client.get(f"/api/v1/pdfs/{document_id}/file", headers=owner)
        denied = client.get(f"/api/v1/pdfs/{document_id}/file", headers=stranger)
        anonymous = client.get(f"/api/v1/pdfs/{document_id}/file")

    assert response.status_code == 200
    assert response.json()["data"] == {
        "document_id": document_id,
        "file_name": "read.pdf",
        "url": "http://files.local/signed",
    }
    storage.presign_get.assert_called_once_with(f"uploads/{document_id}/read.pdf")
    assert (denied.status_code, anonymous.status_code) == (404, 401)


def test_no_link_for_a_deleted_document_or_a_missing_file() -> None:
    client = TestClient(app)
    owner = {"Authorization": f"Bearer {_register_and_login(client, 'reader-gone@example.com')}"}
    workspace_id = _personal_workspace_id(client, owner)
    document_id = _presign_one(
        client, owner, "/api/v1/pdfs/presign", {"workspace_id": workspace_id, "file_names": ["gone.pdf"]}
    )
    storage = _file_storage()
    storage.object_modified_at.return_value = None

    with patch("app.api.v1.endpoints.pdfs.get_storage", return_value=storage):
        missing = client.get(f"/api/v1/pdfs/{document_id}/file", headers=owner)
    assert missing.status_code == 404
    assert "no longer in storage" in missing.json()["message"]

    patch_storage, patch_vector_store, _, _ = _mock_document_deletion_infra()
    with patch_storage, patch_vector_store:
        client.delete(f"/api/v1/pdfs/{document_id}", headers=owner)
    storage.object_modified_at.return_value = datetime.now(UTC)
    with patch("app.api.v1.endpoints.pdfs.get_storage", return_value=storage):
        assert client.get(f"/api/v1/pdfs/{document_id}/file", headers=owner).status_code == 404
    storage.presign_get.assert_not_called()


def test_a_chat_attachment_can_only_be_read_by_the_chat_owner() -> None:
    client = TestClient(app)
    owner = {"Authorization": f"Bearer {_register_and_login(client, 'attach-owner@example.com')}"}
    _register_and_login(client, "attach-member@example.com")
    team = client.post("/api/v1/workspaces", json={"name": "Team"}, headers=owner).json()["data"]["id"]
    client.post(
        f"/api/v1/workspaces/{team}/members", json={"email": "attach-member@example.com"}, headers=owner
    )
    member = {"Authorization": f"Bearer {_register_and_login(client, 'attach-member@example.com')}"}
    conversation = client.post("/api/v1/conversations", json={"workspace_id": team}, headers=owner)
    conversation_id = conversation.json()["data"]["id"]
    document_id = _presign_one(
        client, owner, f"/api/v1/conversations/{conversation_id}/pdfs/presign", {"file_names": ["mine.pdf"]}
    )

    with patch("app.api.v1.endpoints.pdfs.get_storage", return_value=_file_storage()):
        assert client.get(f"/api/v1/pdfs/{document_id}/file", headers=owner).status_code == 200
        assert client.get(f"/api/v1/pdfs/{document_id}/file", headers=member).status_code == 404
