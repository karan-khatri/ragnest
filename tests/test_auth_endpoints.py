from __future__ import annotations

from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from app.main import app

pytestmark = pytest.mark.usefixtures("test_db")


def _register_and_login(client: TestClient, email: str, password: str = "supersecret1") -> str:
    register_response = client.post(
        "/api/v1/auth/register", json={"email": email, "password": password}
    )
    assert register_response.status_code == 200, register_response.text

    login_response = client.post(
        "/api/v1/auth/login", data={"username": email, "password": password}
    )
    assert login_response.status_code == 200, login_response.text
    return login_response.json()["access_token"]  # type: ignore[no-any-return]


def test_register_login_me_roundtrip() -> None:
    client = TestClient(app)
    email = "alice@example.com"

    token = _register_and_login(client, email)

    me_response = client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert me_response.status_code == 200
    assert me_response.json()["data"]["email"] == email


def test_register_duplicate_email_returns_409() -> None:
    client = TestClient(app)
    email = "bob@example.com"
    client.post("/api/v1/auth/register", json={"email": email, "password": "supersecret1"})

    response = client.post(
        "/api/v1/auth/register", json={"email": email, "password": "supersecret1"}
    )
    assert response.status_code == 409


def test_login_wrong_password_returns_401() -> None:
    client = TestClient(app)
    email = "carol@example.com"
    client.post("/api/v1/auth/register", json={"email": email, "password": "supersecret1"})

    response = client.post(
        "/api/v1/auth/login", data={"username": email, "password": "wrong-password"}
    )
    assert response.status_code == 401


def test_presign_requires_authentication() -> None:
    client = TestClient(app)

    unauthenticated = client.post(
        "/api/v1/pdfs/presign", json={"workspace_id": "does-not-matter", "file_names": ["a.pdf"]}
    )
    assert unauthenticated.status_code == 401

    token = _register_and_login(client, "dave@example.com")
    headers = {"Authorization": f"Bearer {token}"}
    workspace_id = client.get("/api/v1/workspaces", headers=headers).json()["data"][0]["id"]
    authenticated = client.post(
        "/api/v1/pdfs/presign",
        json={"workspace_id": workspace_id, "file_names": ["a.pdf"]},
        headers=headers,
    )
    assert authenticated.status_code == 200
    assert authenticated.json()["data"][0]["file_name"] == "a.pdf"


def test_an_unhandled_exception_returns_a_generic_500_not_a_debug_traceback() -> None:
    client = TestClient(app, raise_server_exceptions=False)
    token = _register_and_login(client, "crash-test@example.com")
    headers = {"Authorization": f"Bearer {token}"}

    with patch(
        "app.api.v1.endpoints.auth.get_platform_permissions",
        side_effect=RuntimeError("boom - some unexpected internal failure"),
    ):
        response = client.get("/api/v1/auth/me", headers=headers)

    assert response.status_code == 500
    assert response.json()["message"] == "Internal server error"
    # The real exception message/type/traceback must never reach the caller.
    assert "boom" not in response.text
    assert "RuntimeError" not in response.text
    assert "Traceback" not in response.text
