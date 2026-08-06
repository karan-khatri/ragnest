from __future__ import annotations

import asyncio

from app.services.rag_settings import get_runtime_settings
from app.services.reranker.base import RerankerProvider
from app.services.reranker.cross_encoder import CrossEncoderReranker
from app.services.reranker.noop import NoOpReranker

__all__ = ["RerankerProvider", "get_reranker"]

# Manual cache keyed by the actual runtime config (not @lru_cache, which
# would never invalidate) - only reconstructs (and reloads the cross-encoder
# model) when an admin has actually changed reranker_provider/rag_reranker_model
# via /admin/rag-settings.
_cached_key: tuple[str, str] | None = None
_cached_instance: RerankerProvider | None = None


async def get_reranker() -> RerankerProvider:
    """async so a cache-miss (first call after an admin changes reranker
    settings) can load the model off-thread instead of blocking the event
    loop - CrossEncoderReranker's constructor can download/load a real model
    from disk, and this used to run synchronously on whichever request
    happened to call it first, stalling every other concurrent request for
    the duration."""
    global _cached_key, _cached_instance
    settings = get_runtime_settings()
    key = (settings.reranker_provider, settings.rag_reranker_model)
    if key != _cached_key:
        if settings.reranker_provider == "cross_encoder":
            _cached_instance = await asyncio.to_thread(CrossEncoderReranker, settings.rag_reranker_model)
        elif settings.reranker_provider == "none":
            _cached_instance = NoOpReranker()
        else:
            raise ValueError(f"Unsupported reranker provider: {settings.reranker_provider}")
        _cached_key = key
    assert _cached_instance is not None
    return _cached_instance
