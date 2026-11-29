from __future__ import annotations

from app.core.config import get_settings
from app.services.llm.openai_compatible import OpenAICompatibleProvider


class GrokProvider(OpenAICompatibleProvider):
    """xAI's Grok: an OpenAI-compatible API whose host and key default to
    this deployment's GROK_* settings."""

    def __init__(self, model: str, base_url: str | None = None, api_key: str | None = None) -> None:
        settings = get_settings()
        super().__init__(
            model,
            base_url=base_url or settings.grok_base_url,
            api_key=api_key or settings.grok_api_key,
        )
