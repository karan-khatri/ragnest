from __future__ import annotations

from app.services.llm.base import LLMProvider
from app.services.llm.grok import GrokProvider
from app.services.llm.ollama import OllamaProvider
from app.services.llm.openai_compatible import OpenAICompatibleProvider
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
# actually changed llm_provider/llm_model (or its base_url/key) via
# /admin/rag-settings or /admin/model-providers.
_cached_key: tuple[str, str, str | None, str | None] | None = None
_cached_instance: LLMProvider | None = None


def get_llm_provider(
    provider: str | None = None,
    model: str | None = None,
    *,
    base_url: str | None = None,
    api_key: str | None = None,
) -> LLMProvider:
    """provider/model let a caller override the platform default (e.g. a
    conversation's per-message model choice, see services/rag.py) - omit
    either to fall back to the current runtime settings. base_url/api_key
    belong to that override (see rag_settings.get_llm_connection()) and are
    ignored without one."""
    # Deferred: llm_calls imports app.services.llm.base (a submodule of this
    # package), which forces this __init__.py to run first - an import at
    # module level here would try to import llm_calls before it's finished
    # initializing, a genuine circular import. Deferring to call time breaks
    # it, since by the time get_llm_provider() is actually called, both
    # modules have long since finished loading.
    from app.services.llm_calls import LoggingLLMProvider

    global _cached_key, _cached_instance
    settings = get_runtime_settings()
    is_override = provider is not None or model is not None
    resolved_provider = provider or settings.llm_provider
    resolved_model = model or settings.llm_model
    if not is_override:
        base_url, api_key = settings.llm_base_url, settings.llm_api_key
    key = (resolved_provider, resolved_model, base_url, api_key)
    if key != _cached_key:
        if resolved_provider == "ollama":
            raw_instance: LLMProvider = OllamaProvider(resolved_model, base_url=base_url)
        elif resolved_provider == "grok":
            raw_instance = GrokProvider(resolved_model, base_url=base_url, api_key=api_key)
        elif base_url:
            raw_instance = OpenAICompatibleProvider(resolved_model, base_url=base_url, api_key=api_key)
        else:
            raise ValueError(
                f"Unsupported LLM provider: {resolved_provider} (set its host URL to use it as an "
                "OpenAI-compatible API)"
            )
        # Wrapped once here, the only place a provider is ever constructed -
        # every call site (query rewrite, compression, final generation,
        # title generation, multi-query variants) gets logged to llm_calls
        # for free, with no changes to any of them. See LoggingLLMProvider's
        # own docstring (services/llm_calls.py) for why.
        _cached_instance = LoggingLLMProvider(raw_instance, resolved_provider, resolved_model)
        _cached_key = key
    assert _cached_instance is not None
    return _cached_instance
