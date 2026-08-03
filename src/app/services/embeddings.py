from __future__ import annotations

from functools import lru_cache

import httpx

from app.core.config import get_settings


class OllamaEmbeddings:
    def __init__(self) -> None:
        settings = get_settings()
        self._model = settings.ollama_embedding_model
        self._client = httpx.AsyncClient(base_url=settings.ollama_base_url, timeout=60.0)

    async def embed(self, text: str) -> list[float]:
        response = await self._client.post(
            "/api/embeddings", json={"model": self._model, "prompt": text}
        )
        response.raise_for_status()
        return response.json()["embedding"]  # type: ignore[no-any-return]

    async def close(self) -> None:
        await self._client.aclose()


@lru_cache
def get_embeddings() -> OllamaEmbeddings:
    return OllamaEmbeddings()
