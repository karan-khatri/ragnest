from __future__ import annotations

from app.core.logging import get_rag_pipeline_logger
from app.services.reranker.base import RerankerProvider

logger = get_rag_pipeline_logger()


class NoOpReranker(RerankerProvider):
    """Passes candidates through unchanged - lets you A/B test whether
    reranking helps at all, not just which reranker model does."""

    async def rerank(
        self, query: str, candidates: list[dict[str, object]]
    ) -> list[dict[str, object]]:
        logger.info(
            "RERANK skipped (reranker_provider=none): passing through %d candidates unchanged",
            len(candidates),
        )
        # No reranker score to attach - citations still need a "score" key, so
        # fall back to whatever retrieval-stage score is already present
        # (RRF's fused score, or a single-source retrieval score).
        for candidate in candidates:
            candidate.setdefault("score", candidate.get("rrf_score", 0.0))
        return candidates
