from __future__ import annotations

import asyncio
import contextlib
import time

import httpx

from app.core.config import get_settings
from app.services.embeddings.base import EmbeddingError, EmbeddingProvider

# Keys created in MongoDB Atlas (prefix "al-") authenticate against
# ai.mongodb.com; keys created on Voyage's own site use api.voyageai.com.
# An explicit ModelProvider.base_url always wins over this guess.
_ATLAS_BASE_URL = "https://ai.mongodb.com/v1"
_VOYAGE_BASE_URL = "https://api.voyageai.com/v1"
_MAX_ATTEMPTS = 6
_MAX_TEXTS_PER_REQUEST = 128


def _estimate_tokens(text: str) -> int:
    # Deliberately pessimistic (code and identifiers tokenize into more tokens
    # than prose) so a batch built from this estimate stays under the
    # per-minute token limit instead of just touching it.
    return len(text) // 3 + 1


class VoyageEmbeddings(EmbeddingProvider):
    """Voyage AI (MongoDB) embeddings over plain HTTP, like OllamaEmbeddings.

    Voyage trains its models to treat a search query and a stored document
    differently, so unlike Ollama it needs to know which one it is embedding:
    embed()/embed_documents() send input_type="document" (what ingestion
    stores), embed_query() sends input_type="query" (what a user asks).

    All requests go through one lock with an optional minimum gap between
    them (voyage_min_interval_seconds), because the free tier allows only a
    few requests per minute; a 429 is retried with a back-off."""

    def __init__(self, model: str, base_url: str | None = None, api_key: str | None = None) -> None:
        settings = get_settings()
        key = api_key or settings.voyage_api_key
        if not key:
            raise EmbeddingError(
                "No Voyage API key: set VOYAGE_API_KEY (or the provider's secret_env_var)."
            )
        resolved_base_url = base_url or (
            _ATLAS_BASE_URL if key.startswith("al-") else _VOYAGE_BASE_URL
        )
        self._model = model
        self._client = httpx.AsyncClient(
            base_url=resolved_base_url.rstrip("/").removesuffix("/embeddings"),
            headers={"Authorization": f"Bearer {key}"},
            timeout=60.0,
        )
        self._min_interval = settings.voyage_min_interval_seconds
        self._batch_tokens = settings.voyage_batch_tokens
        self._lock = asyncio.Lock()
        self._last_request = 0.0

    async def _request(self, texts: list[str], input_type: str) -> list[list[float]]:
        async with self._lock:
            for attempt in range(1, _MAX_ATTEMPTS + 1):
                wait = self._min_interval - (time.monotonic() - self._last_request)
                if wait > 0:
                    await asyncio.sleep(wait)
                response = await self._client.post(
                    "/embeddings",
                    json={"input": texts, "model": self._model, "input_type": input_type},
                )
                self._last_request = time.monotonic()
                if response.status_code == 429 and attempt < _MAX_ATTEMPTS:
                    delay = 0.0
                    with contextlib.suppress(ValueError):
                        delay = float(response.headers.get("retry-after", 0))
                    await asyncio.sleep(delay or min(60.0, 20.0 * attempt))
                    continue
                if response.is_error:
                    detail = response.text
                    with contextlib.suppress(ValueError, AttributeError):
                        detail = response.json().get("detail", detail)
                    raise EmbeddingError(
                        f"Voyage embeddings request failed ({response.status_code}): {detail}"
                    )
                items = sorted(response.json()["data"], key=lambda item: item["index"])
                return [item["embedding"] for item in items]
        raise EmbeddingError("Voyage embeddings request failed: retries exhausted")

    async def embed(self, text: str) -> list[float]:
        return (await self._request([text], "document"))[0]

    async def embed_query(self, text: str) -> list[float]:
        return (await self._request([text], "query"))[0]

    async def embed_documents(self, texts: list[str]) -> list[list[float]]:
        vectors: list[list[float]] = []
        batch: list[str] = []
        batch_tokens = 0
        for text in texts:
            tokens = _estimate_tokens(text)
            if batch and (
                batch_tokens + tokens > self._batch_tokens or len(batch) >= _MAX_TEXTS_PER_REQUEST
            ):
                vectors.extend(await self._request(batch, "document"))
                batch, batch_tokens = [], 0
            batch.append(text)
            batch_tokens += tokens
        if batch:
            vectors.extend(await self._request(batch, "document"))
        return vectors

    async def close(self) -> None:
        await self._client.aclose()
