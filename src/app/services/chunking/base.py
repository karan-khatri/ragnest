from __future__ import annotations

from abc import ABC, abstractmethod


class ChunkingStrategy(ABC):
    @abstractmethod
    async def chunk(self, text: str) -> list[str]:
        """Split extracted document text into chunks ready for embedding."""
