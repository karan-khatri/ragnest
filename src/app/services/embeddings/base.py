from __future__ import annotations

from abc import ABC, abstractmethod


class EmbeddingError(Exception):
    """Raised when an embedding provider rejects or fails on a specific
    input. Carries the provider's own error detail where available, since
    httpx's raise_for_status() discards the response body and only reports
    the generic status line."""


class EmbeddingProvider(ABC):
    @abstractmethod
    async def embed(self, text: str) -> list[float]:
        """Return an embedding vector for the given text."""
