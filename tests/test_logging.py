from __future__ import annotations

import logging
from collections.abc import Iterator
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from app.core.logging import configure_logging, get_rag_pipeline_logger, redact_secrets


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


@pytest.fixture
def _restore_logging() -> Iterator[None]:
    loggers = (logging.getLogger(), get_rag_pipeline_logger())
    saved = [(logger, logger.level, list(logger.handlers), logger.propagate) for logger in loggers]
    for logger in loggers:
        logger.handlers.clear()  # configure_logging() closes whatever it finds
    yield
    for logger, level, handlers, propagate in saved:
        for handler in logger.handlers:
            handler.close()
        logger.handlers[:] = handlers
        logger.setLevel(level)
        logger.propagate = propagate


@pytest.mark.usefixtures("_restore_logging")
@pytest.mark.parametrize(("level", "kept"), [("INFO", False), ("DEBUG", True)])
def test_the_pipeline_log_holds_debug_detail_only_at_debug_level(tmp_path: Path, level: str, kept: bool) -> None:
    configure_logging(level, str(tmp_path))
    rag_logger = get_rag_pipeline_logger()

    rag_logger.info("a step ran")
    rag_logger.debug("the passage text")

    written = (tmp_path / "rag_pipeline.log").read_text(encoding="utf-8")
    assert "a step ran" in written
    assert ("the passage text" in written) is kept



@pytest.mark.usefixtures("_restore_logging")
@pytest.mark.parametrize(("level", "kept"), [("INFO", False), ("DEBUG", True)])
def test_a_search_query_in_a_logged_url_is_hidden_above_debug(tmp_path: Path, level: str, kept: bool) -> None:
    configure_logging(level, str(tmp_path))

    # The shape httpx and the web search client log requests in.
    logging.getLogger("httpx").info(
        'HTTP Request: %s %s "%s"', "GET", "https://search.example/html?q=my+salary&kl=us", "HTTP/1.1 200 OK"
    )

    written = (tmp_path / "app.log").read_text(encoding="utf-8")
    assert "https://search.example/html?" in written and "200 OK" in written
    assert ("my+salary" in written) is kept
