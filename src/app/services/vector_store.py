from __future__ import annotations

import asyncio
from functools import lru_cache
from urllib.parse import urlparse

import weaviate
from weaviate.classes.config import Configure, DataType, Property
from weaviate.classes.query import Filter

from app.core.config import get_settings


def _parse_http_url(url: str) -> tuple[str, int]:
    parsed = urlparse(url)
    return parsed.hostname or "localhost", parsed.port or 8080


class WeaviateStore:
    def __init__(self) -> None:
        settings = get_settings()
        self._collection_name = settings.weaviate_collection_name
        host, port = _parse_http_url(settings.weaviate_url)
        self._client = weaviate.connect_to_custom(
            http_host=host,
            http_port=port,
            http_secure=False,
            grpc_host=host,
            grpc_port=settings.weaviate_grpc_port,
            grpc_secure=False,
        )

    def ensure_schema(self) -> None:
        if not self._client.collections.exists(self._collection_name):
            self._client.collections.create(
                self._collection_name,
                vector_config=Configure.Vectors.self_provided(),
                properties=[
                    Property(name="document_id", data_type=DataType.TEXT),
                    Property(name="user_id", data_type=DataType.TEXT),
                    Property(name="chunk_index", data_type=DataType.INT),
                    Property(name="text", data_type=DataType.TEXT),
                    Property(name="filename", data_type=DataType.TEXT),
                ],
            )

    async def upsert_chunks(
        self,
        document_id: str,
        user_id: str,
        filename: str,
        chunks: list[str],
        vectors: list[list[float]],
    ) -> None:
        def _upsert() -> None:
            collection = self._client.collections.get(self._collection_name)
            with collection.batch.dynamic() as batch:
                for index, (chunk, vector) in enumerate(zip(chunks, vectors, strict=True)):
                    batch.add_object(
                        properties={
                            "document_id": document_id,
                            "user_id": user_id,
                            "chunk_index": index,
                            "text": chunk,
                            "filename": filename,
                        },
                        vector=vector,
                    )

        await asyncio.to_thread(_upsert)

    async def search(
        self, user_id: str, query_vector: list[float], top_k: int
    ) -> list[dict[str, object]]:
        def _search() -> list[dict[str, object]]:
            collection = self._client.collections.get(self._collection_name)
            response = collection.query.near_vector(
                near_vector=query_vector,
                limit=top_k,
                filters=Filter.by_property("user_id").equal(user_id),
                return_properties=["document_id", "text", "filename", "chunk_index"],
            )
            return [obj.properties for obj in response.objects]

        return await asyncio.to_thread(_search)

    def close(self) -> None:
        self._client.close()


@lru_cache
def get_vector_store() -> WeaviateStore:
    return WeaviateStore()
