from __future__ import annotations

import contextlib

import httpx

from app.services.embeddings.base import EmbeddingError, EmbeddingProvider

_MAX_TEXTS_PER_REQUEST = 64


class OpenAICompatibleEmbeddings(EmbeddingProvider):
    """Any API that speaks OpenAI's embeddings protocol. base_url includes the
    version prefix (e.g. "https://api.example.com/v1"); api_key may be empty
    for servers that don't require one."""

    def __init__(self, model: str, base_url: str, api_key: str | None = None) -> None:
        self._model = model
        self._client = httpx.AsyncClient(
            # Tolerates a host URL pasted as the full endpoint.
            base_url=base_url.rstrip("/").removesuffix("/embeddings"),
            headers={"Authorization": f"Bearer {api_key}"} if api_key else {},
            timeout=60.0,
        )

    async def _request(self, texts: list[str]) -> list[list[float]]:
        response = await self._client.post("/embeddings", json={"model": self._model, "input": texts})
        if response.is_error:
            detail = response.text
            with contextlib.suppress(ValueError, AttributeError):
                detail = response.json().get("error", detail)
            raise EmbeddingError(f"Embeddings request failed ({response.status_code}): {detail}")
        items = sorted(response.json()["data"], key=lambda item: item["index"])
        return [item["embedding"] for item in items]

    async def embed(self, text: str) -> list[float]:
        return (await self._request([text]))[0]

    async def embed_documents(self, texts: list[str]) -> list[list[float]]:
        vectors: list[list[float]] = []
        for start in range(0, len(texts), _MAX_TEXTS_PER_REQUEST):
            vectors.extend(await self._request(texts[start : start + _MAX_TEXTS_PER_REQUEST]))
        return vectors

    async def close(self) -> None:
        await self._client.aclose()
