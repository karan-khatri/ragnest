from __future__ import annotations

import asyncio
import time
from functools import lru_cache

from sentence_transformers import CrossEncoder

from app.core.config import get_settings
from app.core.logging import get_rag_pipeline_logger

logger = get_rag_pipeline_logger()


class CrossEncoderReranker:
    def __init__(self) -> None:
        settings = get_settings()
        self._model_name = settings.rag_reranker_model
        logger.info("RERANKER loading model %r", self._model_name)
        self._model = CrossEncoder(self._model_name)
        logger.info("RERANKER model %r loaded", self._model_name)

    async def rerank(
        self, query: str, candidates: list[dict[str, object]]
    ) -> list[dict[str, object]]:
        logger.info(
            "RERANK request: query=%r candidate_count=%d model=%s",
            query,
            len(candidates),
            self._model_name,
        )
        if not candidates:
            logger.info("RERANK skipped: no candidates")
            return []

        def _rerank() -> list[dict[str, object]]:
            pairs = [(query, str(candidate.get("text", ""))) for candidate in candidates]
            start = time.perf_counter()
            scores = self._model.predict(pairs)
            duration_ms = (time.perf_counter() - start) * 1000
            ranked = sorted(zip(candidates, scores, strict=True), key=lambda pair: pair[1], reverse=True)
            for candidate, score in zip(candidates, scores, strict=True):
                logger.debug(
                    "RERANK score id=%s score=%.6f text=%r",
                    candidate.get("id"),
                    score,
                    candidate.get("text"),
                )
            logger.info("RERANK scored %d pairs in %.1fms", len(pairs), duration_ms)
            return [candidate for candidate, _ in ranked]

        ranked = await asyncio.to_thread(_rerank)
        logger.info("RERANK sorted order (highest first): %s", [item.get("id") for item in ranked])
        return ranked


@lru_cache
def get_reranker() -> CrossEncoderReranker:
    return CrossEncoderReranker()
