from __future__ import annotations

from abc import ABC, abstractmethod


class RerankerProvider(ABC):
    @abstractmethod
    async def rerank(
        self, query: str, candidates: list[dict[str, object]]
    ) -> list[dict[str, object]]:
        """Return candidates reordered by relevance to the query."""
