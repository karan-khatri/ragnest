from __future__ import annotations

import asyncio
from functools import lru_cache

from sentence_transformers import CrossEncoder

from app.core.config import get_settings


class CrossEncoderReranker:
    def __init__(self) -> None:
        settings = get_settings()
        self._model = CrossEncoder(settings.rag_reranker_model)

    async def rerank(
        self, query: str, candidates: list[dict[str, object]]
    ) -> list[dict[str, object]]:
        if not candidates:
            return []

        def _rerank() -> list[dict[str, object]]:
            pairs = [(query, str(candidate.get("text", ""))) for candidate in candidates]
            scores = self._model.predict(pairs)
            ranked = sorted(zip(candidates, scores, strict=True), key=lambda pair: pair[1], reverse=True)
            return [candidate for candidate, _ in ranked]

        return await asyncio.to_thread(_rerank)


@lru_cache
def get_reranker() -> CrossEncoderReranker:
    return CrossEncoderReranker()
