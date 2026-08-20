from __future__ import annotations

import json
from collections.abc import AsyncIterator

import httpx

from app.core.config import get_settings
from app.services.llm.base import LLMProvider, TokenUsage


class OllamaProvider(LLMProvider):
    def __init__(self, model: str, base_url: str | None = None) -> None:
        settings = get_settings()
        self._model = model
        self._client = httpx.AsyncClient(
            base_url=base_url or settings.ollama_base_url, timeout=settings.llm_request_timeout_seconds
        )

    async def stream_generate(
        self,
        messages: list[dict[str, str]],
        *,
        temperature: float,
        top_p: float,
        max_tokens: int | None,
        usage: TokenUsage | None = None,
    ) -> AsyncIterator[str]:
        options: dict[str, float | int] = {"temperature": temperature, "top_p": top_p}
        if max_tokens is not None:
            options["num_predict"] = max_tokens
        async with self._client.stream(
            "POST",
            "/api/chat",
            json={
                "model": self._model,
                "messages": messages,
                "stream": True,
                "options": options,
            },
        ) as response:
            response.raise_for_status()
            async for line in response.aiter_lines():
                if not line:
                    continue
                chunk = json.loads(line)
                content = chunk.get("message", {}).get("content", "")
                if content:
                    yield content
                if chunk.get("done"):
                    if usage is not None:
                        usage.prompt_tokens = chunk.get("prompt_eval_count")
                        usage.completion_tokens = chunk.get("eval_count")
                    break

    async def close(self) -> None:
        await self._client.aclose()
