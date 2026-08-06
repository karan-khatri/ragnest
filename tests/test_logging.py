from __future__ import annotations

from unittest.mock import MagicMock, patch

from app.core.logging import redact_secrets


def test_redact_secrets_masks_the_configured_grok_api_key() -> None:
    fake_settings = MagicMock(grok_api_key="xai-super-secret-key", jwt_secret_key="")
    with patch("app.core.logging.get_settings", return_value=fake_settings):
        result = redact_secrets("Client error '401' Authorization: Bearer xai-super-secret-key")

    assert "xai-super-secret-key" not in result
    assert "***REDACTED***" in result


def test_redact_secrets_masks_the_configured_jwt_secret() -> None:
    fake_settings = MagicMock(grok_api_key="", jwt_secret_key="my-jwt-signing-secret")
    with patch("app.core.logging.get_settings", return_value=fake_settings):
        result = redact_secrets("some error mentioning my-jwt-signing-secret in passing")

    assert "my-jwt-signing-secret" not in result
    assert "***REDACTED***" in result


def test_redact_secrets_leaves_unrelated_text_untouched() -> None:
    fake_settings = MagicMock(grok_api_key="xai-super-secret-key", jwt_secret_key="jwt-secret")
    with patch("app.core.logging.get_settings", return_value=fake_settings):
        result = redact_secrets("connection timed out after 30s")

    assert result == "connection timed out after 30s"


def test_redact_secrets_handles_empty_secrets_without_erroring() -> None:
    fake_settings = MagicMock(grok_api_key="", jwt_secret_key="")
    with patch("app.core.logging.get_settings", return_value=fake_settings):
        result = redact_secrets("nothing to redact here")

    assert result == "nothing to redact here"
