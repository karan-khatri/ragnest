from __future__ import annotations

import asyncio

from app.services.rag_settings import get_runtime_settings
from app.services.reranker.base import RerankerProvider
from app.services.reranker.cross_encoder import CrossEncoderReranker
from app.services.reranker.noop import NoOpReranker
from app.services.reranker.qwen3 import Qwen3Reranker
from app.services.reranker.voyage import VoyageReranker

__all__ = ["RerankerProvider", "get_reranker"]

# Manual cache keyed by the actual runtime config (not @lru_cache, which
# would never invalidate) - only reconstructs (and reloads the cross-encoder
# model) when an admin has actually changed the RetrievalConfig's reranker
# provider/model (or its base_url/key) via /admin/rag-settings or
# /admin/model-providers. reranker_provider=None (no
# reranker_provider_id set) means reranking is disabled - see
# db/models.py's RetrievalConfig docstring.
_cached_key: tuple[str | None, str | None, str | None, str | None] | None = None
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
    key = (
        settings.reranker_provider,
        settings.reranker_model,
        settings.reranker_base_url,
        settings.reranker_api_key,
    )
    if key != _cached_key:
        previous_instance = _cached_instance
        if settings.reranker_provider is None:
            _cached_instance = NoOpReranker()
        elif settings.reranker_provider == "cross_encoder":
            assert settings.reranker_model is not None
            _cached_instance = await asyncio.to_thread(CrossEncoderReranker, settings.reranker_model)
        elif settings.reranker_provider == "qwen3":
            assert settings.reranker_model is not None
            _cached_instance = await asyncio.to_thread(Qwen3Reranker, settings.reranker_model)
        elif settings.reranker_provider == "voyage":
            assert settings.reranker_model is not None
            _cached_instance = VoyageReranker(
                settings.reranker_model, settings.reranker_base_url, settings.reranker_api_key
            )
        else:
            raise ValueError(f"Unsupported reranker provider: {settings.reranker_provider}")
        _cached_key = key
        if previous_instance is not None:
            await previous_instance.close()
    assert _cached_instance is not None
    return _cached_instance
