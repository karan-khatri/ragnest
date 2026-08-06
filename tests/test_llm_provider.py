from __future__ import annotations

from unittest.mock import MagicMock, patch

import pytest

import app.services.llm as llm_module
from app.services.llm import get_llm_provider
from app.services.llm.grok import GrokProvider
from app.services.llm.ollama import OllamaProvider


def _reset_cache() -> None:
    llm_module._cached_key = None
    llm_module._cached_instance = None


def test_get_llm_provider_returns_ollama_for_default_setting() -> None:
    _reset_cache()
    fake_settings = MagicMock(llm_provider="ollama", llm_model="llama3.2", llm_base_url=None, llm_api_key=None)

    with patch("app.services.llm.get_runtime_settings", return_value=fake_settings):
        provider = get_llm_provider()

    assert isinstance(provider, OllamaProvider)
    _reset_cache()


def test_get_llm_provider_returns_grok_when_configured() -> None:
    _reset_cache()
    fake_settings = MagicMock(llm_provider="grok", llm_model="grok-4", llm_base_url=None, llm_api_key=None)

    with patch("app.services.llm.get_runtime_settings", return_value=fake_settings):
        provider = get_llm_provider()

    assert isinstance(provider, GrokProvider)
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
