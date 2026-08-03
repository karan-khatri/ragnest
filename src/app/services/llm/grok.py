from __future__ import annotations

import json
from collections.abc import AsyncIterator

import httpx

from app.core.config import get_settings
from app.services.llm.base import LLMProvider


class GrokProvider(LLMProvider):
    """xAI's Grok, via its OpenAI-compatible chat completions API."""

    def __init__(self) -> None:
        settings = get_settings()
        self._model = settings.llm_model
        self._temperature = settings.llm_temperature
        self._client = httpx.AsyncClient(
            base_url=settings.grok_base_url,
            headers={"Authorization": f"Bearer {settings.grok_api_key}"},
            timeout=120.0,
        )

    async def stream_generate(self, messages: list[dict[str, str]]) -> AsyncIterator[str]:
        async with self._client.stream(
            "POST",
            "/chat/completions",
            json={
                "model": self._model,
                "messages": messages,
                "stream": True,
                "temperature": self._temperature,
            },
        ) as response:
            response.raise_for_status()
            async for line in response.aiter_lines():
                if not line.startswith("data: "):
                    continue
                payload = line.removeprefix("data: ").strip()
                if payload == "[DONE]":
                    break
                chunk = json.loads(payload)
                content = chunk["choices"][0]["delta"].get("content")
                if content:
                    yield content

    async def close(self) -> None:
        await self._client.aclose()
