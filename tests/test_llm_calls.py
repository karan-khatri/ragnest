from __future__ import annotations

from unittest.mock import MagicMock, patch

import pytest

from app.services.llm_calls import (
    MODEL_PRICING,
    _price_for,
    list_llm_calls,
    record_llm_call,
)


def test_price_for_is_zero_for_free_providers() -> None:
    assert _price_for("ollama", "llama3.2", 100, 50) == 0.0
    assert _price_for("sentence_transformers", "BAAI/bge-base-en-v1.5", 100, None) == 0.0


def test_price_for_is_none_for_an_unpriced_model() -> None:
    assert _price_for("grok", "grok-4", 100, 50) is None


def test_price_for_computes_from_the_pricing_table_when_present() -> None:
    MODEL_PRICING[("grok", "grok-test-model")] = (1.0, 2.0)
    try:
        # 1000 prompt tokens @ $1.0/1K + 500 completion tokens @ $2.0/1K
        assert _price_for("grok", "grok-test-model", 1000, 500) == pytest.approx(2.0)
    finally:
        del MODEL_PRICING[("grok", "grok-test-model")]


def test_price_for_is_none_when_tokens_are_unknown() -> None:
    MODEL_PRICING[("grok", "grok-test-model")] = (1.0, 2.0)
    try:
        assert _price_for("grok", "grok-test-model", None, None) is None
    finally:
        del MODEL_PRICING[("grok", "grok-test-model")]


@pytest.mark.usefixtures("capture_model_text")
async def test_record_llm_call_persists_expected_fields(test_db: None) -> None:
    call = await record_llm_call(
        call_type="llm",
        provider="ollama",
        model="llama3.2",
        prompt_text="What is the capital of France?",
        response_text="Paris.",
        prompt_tokens=12,
        completion_tokens=3,
        latency_ms=250,
        success=True,
        error_message=None,
    )

    assert call.call_type == "llm"
    assert call.provider == "ollama"
    assert call.model == "llama3.2"
    assert call.prompt_text == "What is the capital of France?"
    assert call.response_text == "Paris."
    assert call.prompt_tokens == 12
    assert call.completion_tokens == 3
    assert call.total_tokens == 15
    assert call.latency_ms == 250
    assert call.cost_usd == 0.0  # ollama is always free
    assert call.success is True
    assert call.error_message is None


async def test_record_llm_call_persists_a_failure(test_db: None) -> None:
    call = await record_llm_call(
        call_type="embedding",
        provider="ollama",
        model="mxbai-embed-large",
        prompt_text="some text",
        response_text="",
        prompt_tokens=5,
        completion_tokens=None,
        latency_ms=1000,
        success=False,
        error_message="connection refused",
    )

    assert call.success is False
    assert call.error_message == "connection refused"
    assert call.total_tokens == 5


@pytest.mark.usefixtures("capture_model_text")
async def test_record_llm_call_redacts_secrets_in_prompt_and_error(test_db: None) -> None:
    """redact_secrets() itself is already covered by tests/test_logging.py -
    this just confirms record_llm_call() actually calls it on the way in,
    for both prompt_text and error_message."""
    fake_settings = MagicMock(grok_api_key="super-secret-key", jwt_secret_key="")
    with patch("app.core.logging.get_settings", return_value=fake_settings):
        call = await record_llm_call(
            call_type="llm",
            provider="grok",
            model="grok-4",
            prompt_text="my key is super-secret-key",
            response_text="ok",
            prompt_tokens=None,
            completion_tokens=None,
            latency_ms=10,
            success=False,
            error_message="auth failed for super-secret-key",
        )

    assert "super-secret-key" not in call.prompt_text
    assert "super-secret-key" not in (call.error_message or "")
    assert "***REDACTED***" in call.prompt_text


@pytest.mark.usefixtures("capture_model_text")
async def test_list_llm_calls_respects_limit_and_ordering(test_db: None) -> None:
    for i in range(3):
        await record_llm_call(
            call_type="llm",
            provider="ollama",
            model="llama3.2",
            prompt_text=f"prompt {i}",
            response_text=f"response {i}",
            prompt_tokens=1,
            completion_tokens=1,
            latency_ms=1,
            success=True,
            error_message=None,
        )

    calls = await list_llm_calls(limit=2)

    assert len(calls) == 2
    # newest first
    assert calls[0].prompt_text == "prompt 2"


async def test_list_llm_calls_filters_by_provider_model_and_call_type(test_db: None) -> None:
    await record_llm_call(
        call_type="llm",
        provider="ollama",
        model="llama3.2",
        prompt_text="a",
        response_text="a",
        prompt_tokens=1,
        completion_tokens=1,
        latency_ms=1,
        success=True,
        error_message=None,
    )
    await record_llm_call(
        call_type="embedding",
        provider="ollama",
        model="mxbai-embed-large",
        prompt_text="b",
        response_text="b",
        prompt_tokens=1,
        completion_tokens=None,
        latency_ms=1,
        success=True,
        error_message=None,
    )

    llm_only = await list_llm_calls(call_type="llm")
    assert len(llm_only) == 1
    assert llm_only[0].call_type == "llm"

    by_model = await list_llm_calls(model="mxbai-embed-large")
    assert len(by_model) == 1
    assert by_model[0].model == "mxbai-embed-large"


async def test_prompts_and_responses_are_not_stored_by_default(test_db: None) -> None:
    await record_llm_call(
        call_type="llm",
        provider="ollama",
        model="llama3.2",
        prompt_text="what is my bonus?",
        response_text="Your bonus is 5000.",
        prompt_tokens=12,
        completion_tokens=3,
        latency_ms=250,
        success=False,
        error_message="stream cut off",
    )

    [stored] = await list_llm_calls()

    assert stored.prompt_text is None and stored.response_text is None
    # Everything Monitoring needs is still there.
    assert (stored.total_tokens, stored.latency_ms, stored.error_message) == (15, 250, "stream cut off")

