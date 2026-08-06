from __future__ import annotations

from app.services.llm.base import LLMProvider
from app.services.llm.grok import GrokProvider
from app.services.llm.ollama import OllamaProvider
from app.services.rag_settings import get_runtime_settings

__all__ = ["LLMProvider", "collect_response", "get_llm_provider"]


async def collect_response(
    provider: LLMProvider,
    messages: list[dict[str, str]],
    *,
    temperature: float,
    top_p: float,
    max_tokens: int | None,
) -> str:
    """Collects a full stream_generate() response into a single string - the
    shared non-streaming-caller helper for every internal (non-chat-facing)
    LLM call: query classification/rewriting and context compression
    (services/rag.py), multi-query variant generation
    (services/rag_retrieval.py), and title generation. Lives here (not in
    rag.py, which rag_retrieval.py already can't import without a cycle)
    since it's a generic LLMProvider utility, not RAG-specific."""
    text = ""
    async for piece in provider.stream_generate(
        messages, temperature=temperature, top_p=top_p, max_tokens=max_tokens
    ):
        text += piece
    return text

# Manual cache keyed by the actual runtime config (not @lru_cache, which
# would never invalidate) - only reconstructs the provider when an admin has
# actually changed llm_provider/llm_model via /admin/rag-settings. See
# docs/DECISIONS.md.
_cached_key: tuple[str, str] | None = None
_cached_instance: LLMProvider | None = None


def get_llm_provider(provider: str | None = None, model: str | None = None) -> LLMProvider:
    """provider/model let a caller override the platform default (e.g. a
    conversation's per-message model choice, see services/rag.py) - omit
    either to fall back to the current runtime settings."""
    global _cached_key, _cached_instance
    settings = get_runtime_settings()
    resolved_provider = provider or settings.llm_provider
    resolved_model = model or settings.llm_model
    key = (resolved_provider, resolved_model)
    if key != _cached_key:
        if resolved_provider == "ollama":
            _cached_instance = OllamaProvider(resolved_model)
        elif resolved_provider == "grok":
            _cached_instance = GrokProvider(resolved_model)
        else:
            raise ValueError(f"Unsupported LLM provider: {resolved_provider}")
        _cached_key = key
    assert _cached_instance is not None
    return _cached_instance
