from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import AsyncIterator, Coroutine

from sqlalchemy import select

from app.core.config import get_settings
from app.core.logging import redact_secrets
from app.db.models import LLMCall
from app.db.session import async_session_factory
from app.services.embeddings.base import EmbeddingProvider
from app.services.llm.base import LLMProvider, TokenUsage

logger = logging.getLogger(__name__)

# Static $/1K-token pricing, keyed on (provider, model). Anything not listed
# here is unpriced (cost_usd stays NULL, not 0.0) - a missing entry means "we
# don't actually know", which is a different and more honest fact than "this
# is free." Update this table once real pricing for a paid provider (e.g.
# Grok) is known - nothing here is a placeholder guess.
MODEL_PRICING: dict[tuple[str, str], tuple[float, float]] = {}

# Every provider in this set is local/free regardless of which model is
# configured - a verified fact (no per-token bill for a self-hosted Ollama
# model or a local sentence-transformers model), not a pricing-table lookup.
_FREE_PROVIDERS = {"ollama", "sentence_transformers"}

# Rough estimate only - used solely for embedding calls, where the Ollama
# API doesn't reliably return a real token count (see get_embeddings()'s
# wrapper below). ~4 chars/token is the standard rule-of-thumb approximation
# for English text; this is explicitly NOT used anywhere an exact count is
# available (LLM calls always prefer the provider-reported TokenUsage).
_CHARS_PER_TOKEN_ESTIMATE = 4


def _price_for(
    provider: str, model: str, prompt_tokens: int | None, completion_tokens: int | None
) -> float | None:
    if provider in _FREE_PROVIDERS:
        return 0.0
    rate = MODEL_PRICING.get((provider, model))
    if rate is None or prompt_tokens is None or completion_tokens is None:
        return None
    input_per_1k, output_per_1k = rate
    return (prompt_tokens / 1000) * input_per_1k + (completion_tokens / 1000) * output_per_1k


def _estimate_tokens(text: str) -> int:
    return max(1, len(text) // _CHARS_PER_TOKEN_ESTIMATE)


async def record_llm_call(
    *,
    call_type: str,
    provider: str,
    model: str,
    prompt_text: str,
    response_text: str,
    prompt_tokens: int | None,
    completion_tokens: int | None,
    latency_ms: int,
    success: bool,
    error_message: str | None,
) -> LLMCall:
    """Persists one call record. A plain awaitable (not itself
    fire-and-forget) so it's directly testable and directly awaitable by
    anything that wants durability - the fire-and-forget behavior lives one
    layer up, in _log_call_in_background() below, which is what the
    LoggingLLMProvider/LoggingEmbeddingProvider wrappers actually call.

    The prompt and response are stored only with LLM_CALL_CAPTURE_TEXT on (see
    core/config.py). Checked here, the one place a row is written, so no caller
    can store them by accident."""
    capture = get_settings().llm_call_capture_text
    total_tokens = (
        (prompt_tokens or 0) + (completion_tokens or 0)
        if prompt_tokens is not None or completion_tokens is not None
        else None
    )
    call = LLMCall(
        call_type=call_type,
        provider=provider,
        model=model,
        prompt_text=redact_secrets(prompt_text) if capture else None,
        response_text=redact_secrets(response_text) if capture and response_text else None,
        prompt_tokens=prompt_tokens,
        completion_tokens=completion_tokens,
        total_tokens=total_tokens,
        latency_ms=latency_ms,
        cost_usd=_price_for(provider, model, prompt_tokens, completion_tokens),
        success=success,
        error_message=redact_secrets(error_message) if error_message else None,
    )
    async with async_session_factory() as session:
        session.add(call)
        await session.commit()
    return call


# asyncio.create_task() only holds a weak reference to the task it creates -
# without keeping a strong reference somewhere, the task can be garbage
# collected mid-write (a documented asyncio pitfall, not hypothetical). This
# set is that strong reference; each task removes itself on completion via
# its own done-callback.
_background_tasks: set[asyncio.Task[None]] = set()


def log_in_background(write: Coroutine[object, object, object], what: str) -> None:
    """Runs a monitoring write without ever letting a broken one surface as a
    broken chat response or a failed ingestion job - logging is an
    observability concern, not a source of truth, and it must never be able to
    take down the actual feature it's watching."""

    async def _run() -> None:
        try:
            await write
        except Exception:
            logger.exception("Failed to save the %s record", what)

    task = asyncio.create_task(_run())
    _background_tasks.add(task)
    task.add_done_callback(_background_tasks.discard)


def _log_call_in_background(**kwargs: object) -> None:
    log_in_background(record_llm_call(**kwargs), f"{kwargs.get('call_type')} call")  # type: ignore[arg-type]


async def list_llm_calls(
    limit: int = 200,
    provider: str | None = None,
    model: str | None = None,
    call_type: str | None = None,
) -> list[LLMCall]:
    async with async_session_factory() as session:
        query = select(LLMCall).order_by(LLMCall.created_at.desc()).limit(limit)
        if provider is not None:
            query = query.where(LLMCall.provider == provider)
        if model is not None:
            query = query.where(LLMCall.model == model)
        if call_type is not None:
            query = query.where(LLMCall.call_type == call_type)
        result = await session.execute(query)
        return list(result.scalars().all())


def _messages_to_prompt_text(messages: list[dict[str, str]]) -> str:
    return "\n\n".join(f"[{message['role']}] {message['content']}" for message in messages)


class LoggingLLMProvider(LLMProvider):
    """Wraps a real LLMProvider and records every stream_generate() call to
    the llm_calls table, fire-and-forget. Constructed once per (provider,
    model) inside get_llm_provider() (services/llm/__init__.py) - every one
    of the 11 pipeline call sites across rag.py/rag_retrieval.py gets
    instrumented for free, with no changes to any of them."""

    def __init__(self, inner: LLMProvider, provider_name: str, model_name: str) -> None:
        self.inner = inner
        self._provider_name = provider_name
        self._model_name = model_name

    async def stream_generate(
        self,
        messages: list[dict[str, str]],
        *,
        temperature: float,
        top_p: float,
        max_tokens: int | None,
        usage: TokenUsage | None = None,
    ) -> AsyncIterator[str]:
        prompt_text = _messages_to_prompt_text(messages)
        call_usage = TokenUsage()
        response_text = ""
        start = time.perf_counter()
        try:
            async for piece in self.inner.stream_generate(
                messages, temperature=temperature, top_p=top_p, max_tokens=max_tokens, usage=call_usage
            ):
                response_text += piece
                yield piece
        except Exception as exc:
            _log_call_in_background(
                call_type="llm",
                provider=self._provider_name,
                model=self._model_name,
                prompt_text=prompt_text,
                response_text=response_text,
                prompt_tokens=call_usage.prompt_tokens,
                completion_tokens=call_usage.completion_tokens,
                latency_ms=int((time.perf_counter() - start) * 1000),
                success=False,
                error_message=str(exc),
            )
            raise
        else:
            if usage is not None:
                usage.prompt_tokens = call_usage.prompt_tokens
                usage.completion_tokens = call_usage.completion_tokens
            _log_call_in_background(
                call_type="llm",
                provider=self._provider_name,
                model=self._model_name,
                prompt_text=prompt_text,
                response_text=response_text,
                prompt_tokens=call_usage.prompt_tokens,
                completion_tokens=call_usage.completion_tokens,
                latency_ms=int((time.perf_counter() - start) * 1000),
                success=True,
                error_message=None,
            )

    async def close(self) -> None:
        await self.inner.close()


class LoggingEmbeddingProvider(EmbeddingProvider):
    """Wraps a real EmbeddingProvider and records every embed call,
    fire-and-forget - same shape as LoggingLLMProvider. Token counts here
    are estimated from input text length (see _estimate_tokens above), not
    provider-reported: Ollama's /api/embeddings response doesn't reliably
    carry a real token count, unlike /api/chat.

    embed_query()/embed_documents() are forwarded explicitly: if they fell
    through to the base-class defaults they would call self.embed() and so
    always reach the inner provider as a *document* embedding, silently
    losing the query/document distinction providers like Voyage rely on."""

    _MAX_LOGGED_PROMPT_CHARS = 4000

    def __init__(self, inner: EmbeddingProvider, provider_name: str, model_name: str) -> None:
        self.inner = inner
        self._provider_name = provider_name
        self._model_name = model_name

    async def _logged(self, prompt_text: str, prompt_tokens: int, call, response_text) -> object:  # noqa: ANN001
        start = time.perf_counter()
        try:
            result = await call()
        except Exception as exc:
            _log_call_in_background(
                call_type="embedding",
                provider=self._provider_name,
                model=self._model_name,
                prompt_text=prompt_text,
                response_text="",
                prompt_tokens=prompt_tokens,
                completion_tokens=None,
                latency_ms=int((time.perf_counter() - start) * 1000),
                success=False,
                error_message=str(exc),
            )
            raise
        _log_call_in_background(
            call_type="embedding",
            provider=self._provider_name,
            model=self._model_name,
            prompt_text=prompt_text,
            response_text=response_text(result),
            prompt_tokens=prompt_tokens,
            completion_tokens=None,
            latency_ms=int((time.perf_counter() - start) * 1000),
            success=True,
            error_message=None,
        )
        return result

    async def embed(self, text: str) -> list[float]:
        return await self._logged(  # type: ignore[return-value]
            text,
            _estimate_tokens(text),
            lambda: self.inner.embed(text),
            lambda vector: f"<{len(vector)}-dim vector>",
        )

    async def embed_query(self, text: str) -> list[float]:
        return await self._logged(  # type: ignore[return-value]
            text,
            _estimate_tokens(text),
            lambda: self.inner.embed_query(text),
            lambda vector: f"<{len(vector)}-dim vector>",
        )

    async def embed_documents(self, texts: list[str]) -> list[list[float]]:
        joined = "\n---\n".join(texts)[: self._MAX_LOGGED_PROMPT_CHARS]
        return await self._logged(  # type: ignore[return-value]
            joined,
            sum(_estimate_tokens(text) for text in texts),
            lambda: self.inner.embed_documents(texts),
            lambda vectors: f"<{len(vectors)} vectors>",
        )

    async def close(self) -> None:
        await self.inner.close()
