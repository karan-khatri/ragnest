from __future__ import annotations

from functools import lru_cache

from app.core.config import get_settings
from app.services.reranker.base import RerankerProvider
from app.services.reranker.cross_encoder import CrossEncoderReranker
from app.services.reranker.noop import NoOpReranker

__all__ = ["RerankerProvider", "get_reranker"]


@lru_cache
def get_reranker() -> RerankerProvider:
    settings = get_settings()
    if settings.reranker_provider == "cross_encoder":
        return CrossEncoderReranker()
    if settings.reranker_provider == "none":
        return NoOpReranker()
    raise ValueError(f"Unsupported reranker provider: {settings.reranker_provider}")
