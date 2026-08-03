from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import AsyncIterator


class LLMProvider(ABC):
    @abstractmethod
    def stream_generate(self, messages: list[dict[str, str]]) -> AsyncIterator[str]:
        """Yield response text chunks for the given chat-style message history."""
