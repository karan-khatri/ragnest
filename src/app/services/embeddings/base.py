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

    async def embed_query(self, text: str) -> list[float]:
        """Embed a search query. Providers that treat queries differently from
        stored documents (Voyage's input_type) override this; everyone else
        just embeds it like any text."""
        return await self.embed(text)

    async def embed_documents(self, texts: list[str]) -> list[list[float]]:
        """Embed many document chunks at once, same order out as in. Default
        is one embed() call per text; API providers override this to batch."""
        return [await self.embed(text) for text in texts]

    async def close(self) -> None:
        """Release any resources held by this provider (e.g. an open HTTP
        connection pool - see OllamaEmbeddings). Default no-op; override
        only if there's actually something to release. get_embeddings()
        (services/embeddings/__init__.py) calls this on the outgoing cached
        instance right before replacing it with a differently-configured
        one, so an admin repeatedly changing embedding settings via PATCH
        /admin/rag-settings doesn't leak a connection pool per change."""
        return None
