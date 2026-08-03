from __future__ import annotations

from functools import lru_cache

from app.core.config import get_settings
from app.services.llm.base import LLMProvider
from app.services.llm.grok import GrokProvider
from app.services.llm.ollama import OllamaProvider

__all__ = ["LLMProvider", "get_llm_provider"]


@lru_cache
def get_llm_provider() -> LLMProvider:
    settings = get_settings()
    if settings.llm_provider == "ollama":
        return OllamaProvider()
    if settings.llm_provider == "grok":
        return GrokProvider()
    raise ValueError(f"Unsupported LLM provider: {settings.llm_provider}")
