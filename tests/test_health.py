from __future__ import annotations

from unittest.mock import patch

from fastapi.testclient import TestClient

from app.core.config import Settings
from app.main import app, create_app


def test_health_check() -> None:
    client = TestClient(app)

    response = client.get("/api/v1/health")

    assert response.status_code == 200
    assert response.json() == {
        "success": True,
        "message": "Service is healthy",
        "data": {"status": "ok"},
        "errors": None,
        "meta": None,
    }


def test_security_headers_are_present_on_every_response() -> None:
    client = TestClient(app)

    response = client.get("/api/v1/health")

    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.headers["x-frame-options"] == "DENY"
    assert response.headers["referrer-policy"] == "strict-origin-when-cross-origin"


def test_docs_and_openapi_are_enabled_in_development() -> None:
    settings = Settings(app_env="development")
    with patch("app.main.get_settings", return_value=settings):
        dev_app = create_app()
    client = TestClient(dev_app)

    assert client.get("/docs").status_code == 200
    assert client.get("/openapi.json").status_code == 200


def test_health_check_reports_unhealthy_if_bootstrap_failed() -> None:
    """Regression test: the Docker healthcheck (Dockerfile) hits this exact
    endpoint - it must not report "healthy" for a process whose
    _bootstrap_infra() (migrations, S3/SQS/Weaviate setup) failed on boot,
    even though that failure is only logged, not fatal, to the process
    itself. See app.state.bootstrap_ok in main.py's lifespan()."""
    client = TestClient(app)
    app.state.bootstrap_ok = False
    try:
        response = client.get("/api/v1/health")
    finally:
        app.state.bootstrap_ok = True

    assert response.status_code == 503


def test_docs_and_openapi_are_disabled_outside_development() -> None:
    settings = Settings(app_env="production", jwt_secret_key="a-real-generated-secret")
    with patch("app.main.get_settings", return_value=settings):
        prod_app = create_app()
    client = TestClient(prod_app)

    assert client.get("/docs").status_code == 404
    assert client.get("/redoc").status_code == 404
    assert client.get("/openapi.json").status_code == 404
