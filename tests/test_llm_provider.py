from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator
from unittest.mock import MagicMock, patch

import pytest

import app.services.llm as llm_module
from app.services.llm import get_llm_provider
from app.services.llm.base import LLMProvider, TokenUsage
from app.services.llm.grok import GrokProvider
from app.services.llm.ollama import OllamaProvider
from app.services.llm.openai_compatible import OpenAICompatibleProvider
from app.services.llm_calls import LoggingLLMProvider
from app.services.llm_calls import _background_tasks as _llm_call_background_tasks


class _FakeStreamResponse:
    """Fakes the async context manager httpx.AsyncClient.stream() returns,
    for exercising OllamaProvider/GrokProvider's own response parsing
    without a real HTTP call. No test in this repo exercised that parsing
    directly before this - it was previously only implicitly hit through the
    real rag.py pipeline in integration-style tests."""

    def __init__(self, lines: list[str]) -> None:
        self._lines = lines

    def raise_for_status(self) -> None:
        return None

    async def aiter_lines(self) -> AsyncIterator[str]:
        for line in self._lines:
            yield line

    async def __aenter__(self) -> _FakeStreamResponse:
        return self

    async def __aexit__(self, *exc_info: object) -> None:
        return None


def _reset_cache() -> None:
    llm_module._cached_key = None
    llm_module._cached_instance = None


async def _flush_background_tasks() -> None:
    """LoggingLLMProvider logs via fire-and-forget asyncio.create_task() -
    tests need this to deterministically wait for the write to land instead
    of guessing with a bare asyncio.sleep(0)."""
    pending = list(_llm_call_background_tasks)
    if pending:
        await asyncio.gather(*pending)


class _FakeProvider(LLMProvider):
    def __init__(self, chunks: list[str], usage: TokenUsage | None = None, error: Exception | None = None) -> None:
        self._chunks = chunks
        self._usage = usage
        self._error = error

    async def stream_generate(
        self,
        messages: list[dict[str, str]],
        *,
        temperature: float,
        top_p: float,
        max_tokens: int | None,
        usage: TokenUsage | None = None,
    ) -> AsyncIterator[str]:
        for chunk in self._chunks:
            yield chunk
        if self._error is not None:
            raise self._error
        if usage is not None and self._usage is not None:
            usage.prompt_tokens = self._usage.prompt_tokens
            usage.completion_tokens = self._usage.completion_tokens


def test_get_llm_provider_returns_ollama_for_default_setting() -> None:
    _reset_cache()
    fake_settings = MagicMock(llm_provider="ollama", llm_model="llama3.2", llm_base_url=None, llm_api_key=None)

    with patch("app.services.llm.get_runtime_settings", return_value=fake_settings):
        provider = get_llm_provider()

    assert isinstance(provider, LoggingLLMProvider)
    assert isinstance(provider.inner, OllamaProvider)
    _reset_cache()


def test_get_llm_provider_returns_grok_when_configured() -> None:
    _reset_cache()
    fake_settings = MagicMock(llm_provider="grok", llm_model="grok-4", llm_base_url=None, llm_api_key=None)

    with patch("app.services.llm.get_runtime_settings", return_value=fake_settings):
        provider = get_llm_provider()

    assert isinstance(provider, LoggingLLMProvider)
    assert isinstance(provider.inner, GrokProvider)
    _reset_cache()


def test_get_llm_provider_raises_for_unsupported_provider() -> None:
    _reset_cache()
    fake_settings = MagicMock(llm_provider="made-up-provider", llm_model="x", llm_base_url=None, llm_api_key=None)

    with (
        patch("app.services.llm.get_runtime_settings", return_value=fake_settings),
        pytest.raises(ValueError, match="Unsupported LLM provider"),
    ):
        get_llm_provider()

    _reset_cache()


def test_get_llm_provider_reuses_the_cached_instance_when_config_is_unchanged() -> None:
    _reset_cache()
    fake_settings = MagicMock(llm_provider="ollama", llm_model="llama3.2", llm_base_url=None, llm_api_key=None)

    with patch("app.services.llm.get_runtime_settings", return_value=fake_settings):
        first = get_llm_provider()
        second = get_llm_provider()

    assert first is second
    _reset_cache()


def test_get_llm_provider_rebuilds_when_the_model_changes() -> None:
    _reset_cache()

    with patch(
        "app.services.llm.get_runtime_settings",
        return_value=MagicMock(llm_provider="ollama", llm_model="llama3.2", llm_base_url=None, llm_api_key=None),
    ):
        first = get_llm_provider()

    with patch(
        "app.services.llm.get_runtime_settings",
        return_value=MagicMock(llm_provider="ollama", llm_model="mistral", llm_base_url=None, llm_api_key=None),
    ):
        second = get_llm_provider()

    assert first is not second
    _reset_cache()


async def test_logging_llm_provider_passes_chunks_through_unchanged(test_db: None) -> None:
    inner = _FakeProvider(["Hello", " there"], usage=TokenUsage(prompt_tokens=10, completion_tokens=2))
    provider = LoggingLLMProvider(inner, "ollama", "llama3.2")

    chunks = [
        chunk
        async for chunk in provider.stream_generate(
            [{"role": "user", "content": "hi"}], temperature=0.7, top_p=1.0, max_tokens=None
        )
    ]

    assert chunks == ["Hello", " there"]


@pytest.mark.usefixtures("capture_model_text")
async def test_logging_llm_provider_records_a_successful_call(test_db: None) -> None:
    inner = _FakeProvider(["answer"], usage=TokenUsage(prompt_tokens=5, completion_tokens=1))
    provider = LoggingLLMProvider(inner, "ollama", "llama3.2")

    async for _ in provider.stream_generate(
        [{"role": "user", "content": "hi"}], temperature=0.7, top_p=1.0, max_tokens=None
    ):
        pass
    await _flush_background_tasks()

    from app.services.llm_calls import list_llm_calls

    calls = await list_llm_calls(call_type="llm")
    assert len(calls) == 1
    assert calls[0].provider == "ollama"
    assert calls[0].model == "llama3.2"
    assert calls[0].response_text == "answer"
    assert calls[0].prompt_tokens == 5
    assert calls[0].completion_tokens == 1
    assert calls[0].success is True


@pytest.mark.usefixtures("capture_model_text")
async def test_logging_llm_provider_records_a_failed_call_and_still_raises(test_db: None) -> None:
    inner = _FakeProvider(["partial"], error=RuntimeError("upstream exploded"))
    provider = LoggingLLMProvider(inner, "ollama", "llama3.2")

    with pytest.raises(RuntimeError, match="upstream exploded"):
        async for _ in provider.stream_generate(
            [{"role": "user", "content": "hi"}], temperature=0.7, top_p=1.0, max_tokens=None
        ):
            pass
    await _flush_background_tasks()

    from app.services.llm_calls import list_llm_calls

    calls = await list_llm_calls(call_type="llm")
    assert len(calls) == 1
    assert calls[0].success is False
    assert calls[0].error_message == "upstream exploded"
    assert calls[0].response_text == "partial"


async def test_ollama_provider_captures_usage_from_the_final_done_line() -> None:
    lines = [
        json.dumps({"message": {"content": "Hel"}, "done": False}),
        json.dumps({"message": {"content": "lo"}, "done": False}),
        json.dumps(
            {"message": {"content": ""}, "done": True, "prompt_eval_count": 12, "eval_count": 4}
        ),
    ]
    provider = OllamaProvider("llama3.2")
    provider._client.stream = MagicMock(return_value=_FakeStreamResponse(lines))  # type: ignore[method-assign]
    usage = TokenUsage()

    chunks = [
        chunk
        async for chunk in provider.stream_generate(
            [{"role": "user", "content": "hi"}], temperature=0.7, top_p=1.0, max_tokens=None, usage=usage
        )
    ]

    assert chunks == ["Hel", "lo"]
    assert usage.prompt_tokens == 12
    assert usage.completion_tokens == 4


async def test_grok_provider_requests_usage_and_captures_it_from_the_final_chunk() -> None:
    lines = [
        f"data: {json.dumps({'choices': [{'delta': {'content': 'Hi'}}]})}",
        f"data: {json.dumps({'choices': [], 'usage': {'prompt_tokens': 7, 'completion_tokens': 2}})}",
        "data: [DONE]",
    ]
    provider = GrokProvider("grok-4", api_key="x")
    captured_body: dict[str, object] = {}

    def _fake_stream(method: str, url: str, json: dict[str, object]) -> _FakeStreamResponse:
        captured_body.update(json)
        return _FakeStreamResponse(lines)

    provider._client.stream = MagicMock(side_effect=_fake_stream)  # type: ignore[method-assign]
    usage = TokenUsage()

    chunks = [
        chunk
        async for chunk in provider.stream_generate(
            [{"role": "user", "content": "hi"}], temperature=0.7, top_p=1.0, max_tokens=None, usage=usage
        )
    ]

    assert chunks == ["Hi"]
    assert usage.prompt_tokens == 7
    assert usage.completion_tokens == 2
    assert captured_body["stream_options"] == {"include_usage": True}


def test_get_llm_provider_uses_the_openai_compatible_adapter_for_a_custom_provider() -> None:
    fake_settings = MagicMock(
        llm_provider="my-gateway", llm_model="m", llm_base_url="https://api.example.com/v1", llm_api_key=None
    )

    with patch("app.services.llm.get_runtime_settings", return_value=fake_settings):
        provider = get_llm_provider()

    assert type(provider.inner) is OpenAICompatibleProvider
    assert str(provider.inner._client.base_url) == "https://api.example.com/v1/"
    assert "authorization" not in provider.inner._client.headers


def test_get_llm_provider_override_uses_the_overrides_own_url_and_key() -> None:
    fake_settings = MagicMock(
        llm_provider="ollama", llm_model="llama3.2", llm_base_url="http://default:11434", llm_api_key=None
    )

    with patch("app.services.llm.get_runtime_settings", return_value=fake_settings):
        provider = get_llm_provider("my-gateway", "m", base_url="https://api.example.com/v1", api_key="k")

    assert str(provider.inner._client.base_url) == "https://api.example.com/v1/"
    assert provider.inner._client.headers["authorization"] == "Bearer k"
