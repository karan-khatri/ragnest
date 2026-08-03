from __future__ import annotations

from unittest.mock import MagicMock, patch

import pytest

from app.services.llm import get_llm_provider
from app.services.llm.grok import GrokProvider
from app.services.llm.ollama import OllamaProvider


def test_get_llm_provider_returns_ollama_for_default_setting() -> None:
    get_llm_provider.cache_clear()

    provider = get_llm_provider()

    assert isinstance(provider, OllamaProvider)
    get_llm_provider.cache_clear()


def test_get_llm_provider_returns_grok_when_configured() -> None:
    get_llm_provider.cache_clear()
    fake_settings = MagicMock(
        llm_provider="grok", grok_api_key="test-key", grok_base_url="https://api.x.ai/v1"
    )

    with patch("app.services.llm.get_settings", return_value=fake_settings):
        provider = get_llm_provider()

    assert isinstance(provider, GrokProvider)
    get_llm_provider.cache_clear()


def test_get_llm_provider_raises_for_unsupported_provider() -> None:
    get_llm_provider.cache_clear()
    fake_settings = MagicMock(llm_provider="made-up-provider")

    with (
        patch("app.services.llm.get_settings", return_value=fake_settings),
        pytest.raises(ValueError, match="Unsupported LLM provider"),
    ):
        get_llm_provider()

    get_llm_provider.cache_clear()
