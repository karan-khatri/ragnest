from __future__ import annotations

import logging
import logging.handlers
from pathlib import Path

_LOG_FORMAT = "%(asctime)s %(levelname)s %(name)s %(message)s"
_MAX_APP_LOG_BYTES = 10 * 1024 * 1024
_MAX_RAG_LOG_BYTES = 25 * 1024 * 1024  # the RAG pipeline log is intentionally exhaustive
_BACKUP_COUNT = 5

RAG_PIPELINE_LOGGER_NAME = "rag_pipeline"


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
    - The "rag_pipeline" logger: `<log_dir>/rag_pipeline.log` only, always
      DEBUG regardless of `level`, and does not propagate to the root logger
      (so it never also floods the general app log). Every step of every chat
      request - rewrite, vector + BM25 candidates, merge, rerank scores,
      compression input/output, the final prompt and answer - in full, not
      summarized. See docs/DECISIONS.md for why this is a separate file.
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

    rag_logger = logging.getLogger(RAG_PIPELINE_LOGGER_NAME)
    rag_logger.setLevel(logging.DEBUG)
    rag_logger.propagate = False
    _reset_handlers(rag_logger)

    rag_file_handler = logging.handlers.RotatingFileHandler(
        log_path / "rag_pipeline.log", maxBytes=_MAX_RAG_LOG_BYTES, backupCount=_BACKUP_COUNT, encoding="utf-8"
    )
    rag_file_handler.setFormatter(formatter)
    rag_logger.addHandler(rag_file_handler)


def get_rag_pipeline_logger() -> logging.Logger:
    return logging.getLogger(RAG_PIPELINE_LOGGER_NAME)
