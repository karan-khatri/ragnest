from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import AsyncIterator
from dataclasses import dataclass


@dataclass
class TokenUsage:
    """A fresh instance of this is created per call and passed in as an
    optional out-parameter (see stream_generate below) - never stored as
    provider instance state, since get_llm_provider()'s cache returns the
    same provider instance to every concurrent caller using the same
    (provider, model); an instance attribute would race under concurrency.
    Fields stay None when a provider can't report them (e.g. the call
    failed before usage was ever returned)."""

    prompt_tokens: int | None = None
    completion_tokens: int | None = None


class LLMProvider(ABC):
    @abstractmethod
    def stream_generate(
        self,
        messages: list[dict[str, str]],
        *,
        temperature: float,
        top_p: float,
        max_tokens: int | None,
        usage: TokenUsage | None = None,
    ) -> AsyncIterator[str]:
        """Yield response text chunks for the given chat-style message
        history. Generation params are read at call time, not passed to the
        constructor - RuntimeRagConfig's temperature/top_p/max_tokens are
        runtime-editable (applies on the next request, no restart), and
        get_llm_provider()'s cache is keyed only on (provider, model) - a
        provider instance is reused across many calls with different
        generation params, so it can't own them.

        `usage`, if given, is mutated in place with prompt/completion token
        counts just before the generator finishes, when the underlying API
        reports them. Every existing caller omits it and is unaffected -
        only the logging wrapper (services/llm_calls.py) passes one, one
        fresh instance per call."""
