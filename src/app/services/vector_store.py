from __future__ import annotations

import asyncio
from functools import lru_cache
from urllib.parse import urlparse

import weaviate
from weaviate.classes.config import Configure, DataType, Property
from weaviate.classes.query import Filter, MetadataQuery

from app.core.config import get_settings
from app.core.logging import get_rag_pipeline_logger

logger = get_rag_pipeline_logger()

_RETURN_PROPERTIES = [
    "document_id",
    "text",
    "filename",
    "chunk_index",
    "page",
    "section",
    "page_label",
    "parent_key",
]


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
        properties = [
            Property(name="document_id", data_type=DataType.TEXT),
            Property(name="user_id", data_type=DataType.TEXT),
            Property(name="workspace_id", data_type=DataType.TEXT),
            Property(name="conversation_id", data_type=DataType.TEXT),
            Property(name="chunk_index", data_type=DataType.INT),
            Property(name="text", data_type=DataType.TEXT),
            Property(name="filename", data_type=DataType.TEXT),
            Property(name="page", data_type=DataType.INT),
            Property(name="section", data_type=DataType.TEXT),
            Property(name="page_label", data_type=DataType.TEXT),
            Property(name="parent_key", data_type=DataType.TEXT),
        ]
        if not self._client.collections.exists(self._collection_name):
            self._client.collections.create(
                self._collection_name,
                vector_config=Configure.Vectors.self_provided(),
                # index_null_state is required for Filter(...).is_none(True), which
                # the retrieval-scoping filter in search() depends on. It can only
                # be set at creation time, not patched onto an existing collection.
                inverted_index_config=Configure.inverted_index(index_null_state=True),
                properties=properties,
            )
            return

        # Collection already exists (e.g. from before workspace_id/conversation_id
        # existed) - add any properties it's missing rather than erroring.
        collection = self._client.collections.get(self._collection_name)
        existing_names = {prop.name for prop in collection.config.get().properties}
        for prop in properties:
            if prop.name not in existing_names:
                collection.config.add_property(prop)

    async def reset_collection(self) -> None:
        """Drops and recreates the collection from scratch. Weaviate locks a
        collection's vector index to whichever dimension its first inserted
        object had - deleting individual documents' chunks (delete_chunks_
        for_document) can't fix a platform-wide embedding_provider switch to
        a different dimension as long as any other still-unprocessed
        document's old-dimension vectors remain in the same shared
        collection (see the comment in upsert_chunks). Called once, up
        front, by Rebuild Index - not per document."""

        def _drop() -> None:
            if self._client.collections.exists(self._collection_name):
                self._client.collections.delete(self._collection_name)

        await asyncio.to_thread(_drop)
        await asyncio.to_thread(self.ensure_schema)

    async def upsert_chunks(
        self,
        document_id: str,
        user_id: str,
        workspace_id: str,
        conversation_id: str | None,
        filename: str,
        chunks: list[str],
        vectors: list[list[float]],
        pages: list[int],
        sections: list[str | None],
        page_labels: list[str | None] | None = None,
        parent_keys: list[str | None] | None = None,
    ) -> None:
        labels = page_labels or [None] * len(chunks)
        parents = parent_keys or [None] * len(chunks)

        def _upsert() -> None:
            collection = self._client.collections.get(self._collection_name)
            with collection.batch.dynamic() as batch:
                for index, (chunk, vector, page, section, label, parent) in enumerate(
                    zip(chunks, vectors, pages, sections, labels, parents, strict=True)
                ):
                    batch.add_object(
                        properties={
                            "document_id": document_id,
                            "user_id": user_id,
                            "workspace_id": workspace_id,
                            "conversation_id": conversation_id,
                            "chunk_index": index,
                            "text": chunk,
                            "filename": filename,
                            "page": page,
                            "section": section,
                            "page_label": label,
                            "parent_key": parent,
                        },
                        vector=vector,
                    )
            # collection.batch.dynamic() doesn't raise on a failed insert (e.g.
            # a vector-dimension mismatch against the collection's existing
            # index, from a mid-flight embedding_provider change) - without
            # this check the caller would report the document "completed"
            # while nothing was actually stored.
            if collection.batch.failed_objects:
                raise RuntimeError(
                    f"{len(collection.batch.failed_objects)} of {len(chunks)} chunk(s) failed to "
                    f"store: {collection.batch.failed_objects[0].message}"
                )

        await asyncio.to_thread(_upsert)

    async def fetch_chunks_by_document(
        self, document_id: str, chunk_indices: list[int]
    ) -> list[dict[str, object]]:
        """Fetches specific chunks of a document by index - used by the
        Procedure retrieval strategy to pull in the chunks immediately before
        / after a matched chunk so a step-by-step answer isn't missing its
        neighbors, without a full similarity search."""
        logger.info(
            "FETCH BY INDEX request: document_id=%s chunk_indices=%s", document_id, chunk_indices
        )
        if not chunk_indices:
            return []

        def _fetch() -> list[dict[str, object]]:
            collection = self._client.collections.get(self._collection_name)
            response = collection.query.fetch_objects(
                filters=Filter.by_property("document_id").equal(document_id)
                & Filter.by_property("chunk_index").contains_any(chunk_indices),
                return_properties=_RETURN_PROPERTIES,
            )
            return [{**obj.properties, "id": str(obj.uuid)} for obj in response.objects]

        results = await asyncio.to_thread(_fetch)
        logger.info("FETCH BY INDEX returned %d result(s)", len(results))
        return results

    async def fetch_chunks_by_parent(self, document_id: str, parent_key: str) -> list[dict[str, object]]:
        """Every chunk of one section of a document, in reading order - used to
        widen a matched chunk to its whole section for the answering prompt."""

        def _fetch() -> list[dict[str, object]]:
            collection = self._client.collections.get(self._collection_name)
            response = collection.query.fetch_objects(
                filters=Filter.by_property("document_id").equal(document_id)
                & Filter.by_property("parent_key").equal(parent_key),
                return_properties=_RETURN_PROPERTIES,
                limit=200,
            )
            items = [{**obj.properties, "id": str(obj.uuid)} for obj in response.objects]
            return sorted(items, key=lambda item: int(item.get("chunk_index") or 0))

        return await asyncio.to_thread(_fetch)

    async def delete_chunks_for_document(self, document_id: str) -> None:
        """Purges every chunk belonging to a document - called by
        delete_document() (services/documents.py) when a document is deleted.
        This is immediate and permanent (unlike the Postgres row, which is
        soft-deleted) - there's no undelete-with-vector-restore flow."""
        logger.info("DELETE CHUNKS request: document_id=%s", document_id)

        def _delete() -> int:
            collection = self._client.collections.get(self._collection_name)
            result = collection.data.delete_many(
                where=Filter.by_property("document_id").equal(document_id)
            )
            return result.successful

        deleted_count = await asyncio.to_thread(_delete)
        logger.info("DELETE CHUNKS deleted %d chunk(s) for document_id=%s", deleted_count, document_id)

    def _scope_filter(self, workspace_id: str, conversation_id: str | None) -> Filter:
        # Retrieval scope: this workspace's shared docs (conversation_id is
        # null) plus this specific conversation's own private docs, if any.
        scope_filter = Filter.by_property("conversation_id").is_none(True)
        if conversation_id is not None:
            scope_filter = scope_filter | Filter.by_property("conversation_id").equal(
                conversation_id
            )
        return Filter.by_property("workspace_id").equal(workspace_id) & scope_filter

    async def search(
        self, workspace_id: str, conversation_id: str | None, query_vector: list[float], top_k: int
    ) -> list[dict[str, object]]:
        logger.info(
            "VECTOR SEARCH request: workspace_id=%s conversation_id=%s top_k=%d "
            "vector_dim=%d vector_preview=%s",
            workspace_id,
            conversation_id,
            top_k,
            len(query_vector),
            query_vector[:5],
        )

        def _search() -> list[dict[str, object]]:
            collection = self._client.collections.get(self._collection_name)
            response = collection.query.near_vector(
                near_vector=query_vector,
                limit=top_k,
                filters=self._scope_filter(workspace_id, conversation_id),
                return_properties=_RETURN_PROPERTIES,
                return_metadata=MetadataQuery(distance=True),
            )
            return [
                {
                    **obj.properties,
                    "id": str(obj.uuid),
                    "distance": obj.metadata.distance,
                }
                for obj in response.objects
            ]

        results = await asyncio.to_thread(_search)
        logger.info("VECTOR SEARCH returned %d results", len(results))
        for rank, item in enumerate(results):
            logger.debug(
                "VECTOR SEARCH result #%d id=%s distance=%s document_id=%s filename=%s "
                "chunk_index=%s text=%r",
                rank,
                item.get("id"),
                item.get("distance"),
                item.get("document_id"),
                item.get("filename"),
                item.get("chunk_index"),
                item.get("text"),
            )
        return results

    async def bm25_search(
        self, workspace_id: str, conversation_id: str | None, query_text: str, top_k: int
    ) -> list[dict[str, object]]:
        logger.info(
            "BM25 SEARCH request: workspace_id=%s conversation_id=%s top_k=%d query=%r",
            workspace_id,
            conversation_id,
            top_k,
            query_text,
        )

        def _search() -> list[dict[str, object]]:
            collection = self._client.collections.get(self._collection_name)
            response = collection.query.bm25(
                query=query_text,
                limit=top_k,
                filters=self._scope_filter(workspace_id, conversation_id),
                return_properties=_RETURN_PROPERTIES,
                return_metadata=MetadataQuery(score=True),
            )
            return [
                {
                    **obj.properties,
                    "id": str(obj.uuid),
                    "score": obj.metadata.score,
                }
                for obj in response.objects
            ]

        results = await asyncio.to_thread(_search)
        logger.info("BM25 SEARCH returned %d results", len(results))
        for rank, item in enumerate(results):
            logger.debug(
                "BM25 SEARCH result #%d id=%s score=%s document_id=%s filename=%s "
                "chunk_index=%s text=%r",
                rank,
                item.get("id"),
                item.get("score"),
                item.get("document_id"),
                item.get("filename"),
                item.get("chunk_index"),
                item.get("text"),
            )
        return results

    def close(self) -> None:
        self._client.close()


@lru_cache
def get_vector_store() -> WeaviateStore:
    return WeaviateStore()
