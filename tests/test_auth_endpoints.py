from __future__ import annotations

from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from app.core.security import DUMMY_PASSWORD_HASH
from app.main import app
from app.services.permissions import bootstrap_grant_platform_role
from app.services.users import authenticate_user, create_user, update_user

pytestmark = pytest.mark.usefixtures("test_db")


def _register_and_login_tokens(
    client: TestClient, email: str, password: str = "supersecret1"
) -> dict[str, str]:
    register_response = client.post(
        "/api/v1/auth/register", json={"email": email, "password": password}
    )
    assert register_response.status_code == 200, register_response.text

    login_response = client.post(
        "/api/v1/auth/login", data={"username": email, "password": password}
    )
    assert login_response.status_code == 200, login_response.text
    return login_response.json()  # type: ignore[no-any-return]


def _register_and_login(client: TestClient, email: str, password: str = "supersecret1") -> str:
    return _register_and_login_tokens(client, email, password)["access_token"]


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


def test_login_unknown_email_returns_401() -> None:
    client = TestClient(app)
    response = client.post(
        "/api/v1/auth/login", data={"username": "nobody@example.com", "password": "whatever1"}
    )
    assert response.status_code == 401


async def test_login_deactivated_user_returns_401() -> None:
    client = TestClient(app)
    email = "dana@example.com"
    user = await create_user(email, "supersecret1")
    admin = await create_user("dana-admin@example.com", "supersecret1")
    await bootstrap_grant_platform_role(admin.id, "platform_admin")
    await update_user(admin.id, user.id, is_active=False)

    response = client.post(
        "/api/v1/auth/login", data={"username": email, "password": "supersecret1"}
    )
    assert response.status_code == 401


async def test_authenticate_user_verifies_password_even_for_an_unknown_email() -> None:
    """Timing-safety regression test: skipping verification for a nonexistent
    account would make that rejection measurably faster than a
    wrong-password rejection, letting response timing enumerate emails."""
    with patch("app.services.users.verify_password", return_value=False) as mock_verify:
        result = await authenticate_user("ghost@example.com", "whatever1")

    assert result is None
    mock_verify.assert_called_once_with("whatever1", DUMMY_PASSWORD_HASH)


def test_login_is_rate_limited_after_repeated_attempts() -> None:
    client = TestClient(app)
    email = "eve@example.com"
    client.post("/api/v1/auth/register", json={"email": email, "password": "supersecret1"})

    responses = [
        client.post("/api/v1/auth/login", data={"username": email, "password": "wrong-password"})
        for _ in range(11)
    ]

    assert [r.status_code for r in responses].count(429) >= 1


def test_register_is_rate_limited_after_repeated_attempts() -> None:
    client = TestClient(app)

    responses = [
        client.post(
            "/api/v1/auth/register",
            json={"email": f"flood{i}@example.com", "password": "supersecret1"},
        )
        for i in range(6)
    ]

    assert [r.status_code for r in responses].count(429) >= 1


def test_register_rejects_a_password_over_the_max_length() -> None:
    client = TestClient(app)
    response = client.post(
        "/api/v1/auth/register",
        json={"email": "long-password@example.com", "password": "a" * 129},
    )
    assert response.status_code == 422


def test_refresh_rotates_the_refresh_token_and_the_old_one_stops_working() -> None:
    client = TestClient(app)
    tokens = _register_and_login_tokens(client, "frank@example.com")

    first_refresh = client.post(
        "/api/v1/auth/refresh", json={"refresh_token": tokens["refresh_token"]}
    )
    assert first_refresh.status_code == 200
    new_refresh_token = first_refresh.json()["refresh_token"]
    assert new_refresh_token != tokens["refresh_token"]

    # Replaying the original (now-rotated) refresh token must fail.
    replay = client.post(
        "/api/v1/auth/refresh", json={"refresh_token": tokens["refresh_token"]}
    )
    assert replay.status_code == 401

    # The newly issued refresh token still works.
    second_refresh = client.post(
        "/api/v1/auth/refresh", json={"refresh_token": new_refresh_token}
    )
    assert second_refresh.status_code == 200


def test_logout_revokes_the_refresh_token() -> None:
    client = TestClient(app)
    tokens = _register_and_login_tokens(client, "grace@example.com")

    logout_response = client.post(
        "/api/v1/auth/logout", json={"refresh_token": tokens["refresh_token"]}
    )
    assert logout_response.status_code == 200

    refresh_after_logout = client.post(
        "/api/v1/auth/refresh", json={"refresh_token": tokens["refresh_token"]}
    )
    assert refresh_after_logout.status_code == 401


def test_change_password_then_old_password_no_longer_works_and_sessions_are_revoked() -> None:
    client = TestClient(app)
    email = "henry@example.com"
    tokens = _register_and_login_tokens(client, email, password="original-pw1")
    headers = {"Authorization": f"Bearer {tokens['access_token']}"}

    change_response = client.post(
        "/api/v1/auth/change-password",
        json={"current_password": "original-pw1", "password": "new-password1"},
        headers=headers,
    )
    assert change_response.status_code == 200

    old_login = client.post(
        "/api/v1/auth/login", data={"username": email, "password": "original-pw1"}
    )
    assert old_login.status_code == 401

    new_login = client.post(
        "/api/v1/auth/login", data={"username": email, "password": "new-password1"}
    )
    assert new_login.status_code == 200

    # The refresh token issued before the password change must be revoked.
    stale_refresh = client.post(
        "/api/v1/auth/refresh", json={"refresh_token": tokens["refresh_token"]}
    )
    assert stale_refresh.status_code == 401


def test_change_password_rejects_wrong_current_password() -> None:
    client = TestClient(app)
    tokens = _register_and_login_tokens(client, "iris@example.com")
    headers = {"Authorization": f"Bearer {tokens['access_token']}"}

    response = client.post(
        "/api/v1/auth/change-password",
        json={"current_password": "not-the-real-password", "password": "new-password1"},
        headers=headers,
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


def test_an_embedding_error_returns_a_dedicated_502_not_a_generic_500() -> None:
    from app.services.embeddings.base import EmbeddingError

    client = TestClient(app, raise_server_exceptions=False)
    token = _register_and_login(client, "embedding-crash-test@example.com")
    headers = {"Authorization": f"Bearer {token}"}

    with patch(
        "app.api.v1.endpoints.auth.get_platform_permissions",
        side_effect=EmbeddingError("the input length exceeds the context length"),
    ):
        response = client.get("/api/v1/auth/me", headers=headers)

    assert response.status_code == 502
    assert response.json()["message"] == "The embedding service is currently unavailable. Please try again."
