from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import AsyncIterator


class LLMProvider(ABC):
    @abstractmethod
    def stream_generate(
        self,
        messages: list[dict[str, str]],
        *,
        temperature: float,
        top_p: float,
        max_tokens: int | None,
    ) -> AsyncIterator[str]:
        """Yield response text chunks for the given chat-style message
        history. Generation params are read at call time, not passed to the
        constructor - RuntimeRagConfig's temperature/top_p/max_tokens are
        runtime-editable (applies on the next request, no restart), and
        get_llm_provider()'s cache is keyed only on (provider, model) - a
        provider instance is reused across many calls with different
        generation params, so it can't own them."""
