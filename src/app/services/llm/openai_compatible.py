from __future__ import annotations

import json
from collections.abc import AsyncIterator

import httpx

from app.core.config import get_settings
from app.services.llm.base import LLMProvider, TokenUsage


class OpenAICompatibleProvider(LLMProvider):
    """Any API that speaks OpenAI's chat completions protocol. base_url
    includes the version prefix (e.g. "https://api.example.com/v1"); api_key
    may be empty for servers that don't require one."""

    def __init__(self, model: str, base_url: str, api_key: str | None = None) -> None:
        settings = get_settings()
        self._model = model
        self._client = httpx.AsyncClient(
            # Tolerates a host URL pasted as the full endpoint.
            base_url=base_url.rstrip("/").removesuffix("/chat/completions"),
            headers={"Authorization": f"Bearer {api_key}"} if api_key else {},
            timeout=settings.llm_request_timeout_seconds,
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
        body: dict[str, object] = {
            "model": self._model,
            "messages": messages,
            "stream": True,
            "temperature": temperature,
            "top_p": top_p,
            # Without this, the final SSE chunk carries no usage field at
            # all (OpenAI-compatible streaming semantics) - opting in is the
            # only way stream_generate() can ever report real token counts.
            "stream_options": {"include_usage": True},
        }
        if max_tokens is not None:
            body["max_tokens"] = max_tokens
        async with self._client.stream("POST", "/chat/completions", json=body) as response:
            response.raise_for_status()
            async for line in response.aiter_lines():
                if not line.startswith("data: "):
                    continue
                payload = line.removeprefix("data: ").strip()
                if payload == "[DONE]":
                    break
                chunk = json.loads(payload)
                # The final chunk (once stream_options.include_usage is set)
                # carries usage with an empty choices list - guard the index
                # access rather than assuming every chunk has a choice.
                choices = chunk.get("choices") or []
                if choices:
                    content = choices[0]["delta"].get("content")
                    if content:
                        yield content
                chunk_usage = chunk.get("usage")
                if usage is not None and chunk_usage:
                    usage.prompt_tokens = chunk_usage.get("prompt_tokens")
                    usage.completion_tokens = chunk_usage.get("completion_tokens")

    async def close(self) -> None:
        await self._client.aclose()
