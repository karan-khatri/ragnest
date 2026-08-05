from __future__ import annotations

from app.services.llm.base import LLMProvider
from app.services.llm.grok import GrokProvider
from app.services.llm.ollama import OllamaProvider
from app.services.rag_settings import get_runtime_settings

__all__ = ["LLMProvider", "get_llm_provider"]

# Manual cache keyed by the actual runtime config (not @lru_cache, which
# would never invalidate) - only reconstructs the provider when an admin has
# actually changed llm_provider/llm_model via /admin/rag-settings. See
# docs/DECISIONS.md.
_cached_key: tuple[str, str] | None = None
_cached_instance: LLMProvider | None = None


def get_llm_provider() -> LLMProvider:
    global _cached_key, _cached_instance
    settings = get_runtime_settings()
    key = (settings.llm_provider, settings.llm_model)
    if key != _cached_key:
        if settings.llm_provider == "ollama":
            _cached_instance = OllamaProvider(settings.llm_model)
        elif settings.llm_provider == "grok":
            _cached_instance = GrokProvider(settings.llm_model)
        else:
            raise ValueError(f"Unsupported LLM provider: {settings.llm_provider}")
        _cached_key = key
    assert _cached_instance is not None
    return _cached_instance
