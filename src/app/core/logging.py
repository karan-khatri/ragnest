from __future__ import annotations

import logging
import logging.handlers
import re
from pathlib import Path

from app.core.config import get_settings

_LOG_FORMAT = "%(asctime)s %(levelname)s %(name)s %(message)s"
_MAX_APP_LOG_BYTES = 10 * 1024 * 1024
_MAX_RAG_LOG_BYTES = 25 * 1024 * 1024  # the RAG pipeline log is exhaustive at DEBUG
_BACKUP_COUNT = 5

RAG_PIPELINE_LOGGER_NAME = "rag_pipeline"


_URL_QUERY = re.compile(r"""(https?://[^\s?"']+)\?[^\s"']+""")


class _HideUrlQueries(logging.Filter):
    """HTTP libraries log each request's full URL, and a web search carries the
    question in it."""

    def filter(self, record: logging.LogRecord) -> bool:
        message = record.getMessage()
        hidden = _URL_QUERY.sub(r"\1?...", message)
        if hidden != message:
            record.msg, record.args = hidden, None
        return True


def _reset_handlers(logger: logging.Logger) -> None:
    # Closes+detaches any existing handlers before adding new ones, so calling
    # configure_logging() more than once (e.g. once per TestClient-triggered
    # lifespan in the test suite) doesn't leak open file handles.
    for handler in list(logger.handlers):
        handler.close()
        logger.removeHandler(handler)


def configure_logging(level: str, log_dir: str = "logs") -> None:
    """Two independent logging destinations:

    - The root logger: console + `<log_dir>/app.log`, at the configured
      `level`. Every HTTP request, auth attempt, and document/workspace/
      admin/conversation action - everything that isn't part of a RAG chat
      pipeline run.
    - The "rag_pipeline" logger: `<log_dir>/rag_pipeline.log` only, at the
      same `level`, and does not propagate to the root logger (so it never
      also floods the general app log). Every step of every chat request.

    Anything holding a user's words or a document's text - questions, search
    queries, passages, prompts, answers, titles - is logged at DEBUG only, in
    both places. At DEBUG the pipeline log has all of it in full; above that it
    has ids, counts and timings.
    """
    log_path = Path(log_dir)
    log_path.mkdir(parents=True, exist_ok=True)

    formatter = logging.Formatter(_LOG_FORMAT)
    resolved_level = getattr(logging, level.upper(), logging.INFO)

    root_logger = logging.getLogger()
    root_logger.setLevel(resolved_level)
    _reset_handlers(root_logger)

    console_handler = logging.StreamHandler()
    console_handler.setFormatter(formatter)
    root_logger.addHandler(console_handler)

    app_file_handler = logging.handlers.RotatingFileHandler(
        log_path / "app.log", maxBytes=_MAX_APP_LOG_BYTES, backupCount=_BACKUP_COUNT, encoding="utf-8"
    )
    app_file_handler.setFormatter(formatter)
    root_logger.addHandler(app_file_handler)

    if resolved_level > logging.DEBUG:
        for handler in (console_handler, app_file_handler):
            handler.addFilter(_HideUrlQueries())

    rag_logger = logging.getLogger(RAG_PIPELINE_LOGGER_NAME)
    rag_logger.setLevel(resolved_level)
    rag_logger.propagate = False
    _reset_handlers(rag_logger)

    rag_file_handler = logging.handlers.RotatingFileHandler(
        log_path / "rag_pipeline.log", maxBytes=_MAX_RAG_LOG_BYTES, backupCount=_BACKUP_COUNT, encoding="utf-8"
    )
    rag_file_handler.setFormatter(formatter)
    rag_logger.addHandler(rag_file_handler)


def get_rag_pipeline_logger() -> logging.Logger:
    return logging.getLogger(RAG_PIPELINE_LOGGER_NAME)


def redact_secrets(text: str) -> str:
    """Replaces any configured secret value (the Grok API key, the JWT
    signing key) that appears verbatim in `text` with a placeholder.
    Defense in depth for the RAG pipeline log (services/rag.py logs the raw
    str(exc) of any LLM/embedding provider failure, e.g. an HTTP error from
    xAI's API) - not because any known log call today is confirmed to
    include a secret, but because nothing was actively guarding against one
    ending up there via a downstream library's exception message or error
    body."""
    settings = get_settings()
    for secret in (settings.grok_api_key, settings.jwt_secret_key):
        if secret:
            text = text.replace(secret, "***REDACTED***")
    return text
