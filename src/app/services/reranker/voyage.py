from __future__ import annotations

import asyncio
import contextlib

import httpx

from app.core.config import get_settings
from app.core.logging import get_rag_pipeline_logger
from app.services.reranker.base import RerankerError, RerankerProvider

logger = get_rag_pipeline_logger()

# Same key-prefix rule as services/embeddings/voyage.py: MongoDB Atlas keys
# ("al-") and keys from Voyage's own site authenticate against different hosts.
_ATLAS_BASE_URL = "https://ai.mongodb.com/v1"
_VOYAGE_BASE_URL = "https://api.voyageai.com/v1"
# Kept low on purpose: a user is waiting for this chat reply.
_MAX_ATTEMPTS = 3
_MAX_RETRY_DELAY_SECONDS = 30.0


class VoyageReranker(RerankerProvider):
    """Voyage AI's hosted rerank API. The question and every candidate passage
    are sent to Voyage.

    A missing key is reported by rerank(), not the constructor: the app builds
    the reranker at startup, and a configuration mistake there must not stop it
    from booting."""

    def __init__(self, model: str, base_url: str | None = None, api_key: str | None = None) -> None:
        self._model = model
        self._api_key = api_key or get_settings().voyage_api_key
        resolved_base_url = base_url or (
            _ATLAS_BASE_URL if self._api_key.startswith("al-") else _VOYAGE_BASE_URL
        )
        self._client = httpx.AsyncClient(
            base_url=resolved_base_url.rstrip("/").removesuffix("/rerank"),
            headers={"Authorization": f"Bearer {self._api_key}"} if self._api_key else {},
            timeout=60.0,
        )

    async def rerank(
        self, query: str, candidates: list[dict[str, object]]
    ) -> list[dict[str, object]]:
        logger.info("RERANK request: candidate_count=%d model=%s", len(candidates), self._model)
        logger.debug("RERANK query: %r", query)
        if not candidates:
            logger.info("RERANK skipped: no candidates")
            return []
        if not self._api_key:
            raise RerankerError("No Voyage API key: set VOYAGE_API_KEY (or the provider's secret_env_var).")

        body = {
            "model": self._model,
            "query": query,
            "documents": [str(candidate.get("text", "")) for candidate in candidates],
        }
        for attempt in range(1, _MAX_ATTEMPTS + 1):
            response = await self._client.post("/rerank", json=body)
            if response.status_code != 429 or attempt == _MAX_ATTEMPTS:
                break
            delay = 0.0
            with contextlib.suppress(ValueError):
                delay = float(response.headers.get("retry-after", 0))
            await asyncio.sleep(min(delay or 5.0 * attempt, _MAX_RETRY_DELAY_SECONDS))

        if response.is_error:
            detail = response.text
            with contextlib.suppress(ValueError, AttributeError):
                detail = response.json().get("detail", detail)
            raise RerankerError(f"Voyage rerank request failed ({response.status_code}): {detail}")

        ranked: list[dict[str, object]] = []
        for item in sorted(response.json()["data"], key=lambda item: item["relevance_score"], reverse=True):
            candidate = candidates[item["index"]]
            # Attached for downstream use (citations), as CrossEncoderReranker does.
            candidate["score"] = float(item["relevance_score"])
            ranked.append(candidate)
        logger.info("RERANK sorted order (highest first): %s", [item.get("id") for item in ranked])
        return ranked

    async def close(self) -> None:
        await self._client.aclose()
