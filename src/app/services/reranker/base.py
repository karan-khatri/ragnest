from __future__ import annotations

from abc import ABC, abstractmethod


class RerankerError(Exception):
    """Raised when a reranker can't score the candidates, carrying the
    provider's own error detail where available."""


class RerankerProvider(ABC):
    @abstractmethod
    async def rerank(
        self, query: str, candidates: list[dict[str, object]]
    ) -> list[dict[str, object]]:
        """Return candidates reordered by relevance to the query."""

    async def close(self) -> None:
        """Release any resources held by this reranker (e.g. an open HTTP
        connection pool). Default no-op."""
        return None
