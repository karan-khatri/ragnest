from __future__ import annotations

import asyncio
import re
import uuid
from functools import lru_cache
from urllib.parse import urlparse

import weaviate
from weaviate.classes.config import Configure, DataType, Property
from weaviate.classes.query import Filter, MetadataQuery
from weaviate.exceptions import WeaviateQueryError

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
# Chunks read per request when a whole document is fetched.
_FETCH_PAGE_SIZE = 500
# What Weaviate says when a query vector's size differs from the stored ones.
_DIMENSION_MISMATCH = "vector lengths don't match"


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
        # A rebuild builds a new collection beside the one in use and then
        # points this alias at it. Until the first rebuild there is no alias and
        # the configured collection name is the one in use.
        self._alias_name = f"{self._collection_name}Active"
        self._rebuild_name: str | None = None

    def active_collection_name(self) -> str:
        alias = self._client.alias.get(alias_name=self._alias_name)
        return alias.collection if alias is not None else self._collection_name

    def _collection(self, name: str | None = None):  # type: ignore[no-untyped-def]
        return self._client.collections.get(name or self.active_collection_name())

    def ensure_schema(self, name: str | None = None) -> None:
        name = name or self.active_collection_name()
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
        if not self._client.collections.exists(name):
            self._client.collections.create(
                name,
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
        collection = self._client.collections.get(name)
        existing_names = {prop.name for prop in collection.config.get().properties}
        for prop in properties:
            if prop.name not in existing_names:
                collection.config.add_property(prop)

    async def create_rebuild_collection(self) -> str:
        """An empty collection for Rebuild Index to fill, leaving the one in use
        untouched. Weaviate fixes a collection's vector size at its first
        insert, so switching to an embedding model of another size needs a new
        collection anyway."""

        def _create() -> str:
            active = self.active_collection_name()
            # Leftovers of a rebuild that was interrupted before it could clean up.
            leftover = re.compile(rf"^{re.escape(self._collection_name)}_[0-9a-f]{{8}}$", re.IGNORECASE)
            for existing in self._client.collections.list_all(simple=True):
                if existing != active and leftover.match(existing):
                    self._client.collections.delete(existing)
            name = f"{self._collection_name}_{uuid.uuid4().hex[:8]}"
            self.ensure_schema(name)
            return name

        self._rebuild_name = await asyncio.to_thread(_create)
        return self._rebuild_name

    async def activate_collection(self, name: str) -> None:
        """Switches reads and writes to a rebuilt collection, then drops the one
        it replaces."""

        def _activate() -> None:
            previous = self.active_collection_name()
            if self._client.alias.get(alias_name=self._alias_name) is None:
                self._client.alias.create(alias_name=self._alias_name, target_collection=name)
            else:
                self._client.alias.update(alias_name=self._alias_name, new_target_collection=name)
            # The switch must be confirmed before anything is deleted.
            if self.active_collection_name().lower() != name.lower():
                raise RuntimeError(f"Could not switch the index to collection {name}")
            if previous.lower() != name.lower() and self._client.collections.exists(previous):
                self._client.collections.delete(previous)

        await asyncio.to_thread(_activate)
        self._rebuild_name = None

    async def discard_collection(self, name: str) -> None:
        """Drops an unfinished rebuild; never the collection in use."""

        def _discard() -> None:
            if self.active_collection_name().lower() != name.lower():
                self._client.collections.delete(name)

        self._rebuild_name = None
        await asyncio.to_thread(_discard)

    async def fetch_all_chunks(
        self, document_id: str, include_vector: bool = False
    ) -> list[dict[str, object]]:
        """Every stored chunk of a document in reading order, read from the
        collection in use. With include_vector, each also has "vector"."""

        def _fetch() -> list[dict[str, object]]:
            collection = self._collection()
            chunks: list[dict[str, object]] = []
            start = 0
            while True:
                response = collection.query.fetch_objects(
                    filters=Filter.by_property("document_id").equal(document_id)
                    & Filter.by_property("chunk_index").greater_or_equal(start)
                    & Filter.by_property("chunk_index").less_than(start + _FETCH_PAGE_SIZE),
                    return_properties=_RETURN_PROPERTIES,
                    include_vector=include_vector,
                    # Room for duplicates left by an upload processed twice.
                    limit=_FETCH_PAGE_SIZE * 4,
                )
                if not response.objects:
                    break
                for obj in response.objects:
                    item = {**obj.properties, "id": str(obj.uuid)}
                    if include_vector:
                        item["vector"] = obj.vector["default"]
                    chunks.append(item)
                start += _FETCH_PAGE_SIZE
            unique = {int(item["chunk_index"]): item for item in chunks}  # type: ignore[call-overload]
            return [unique[index] for index in sorted(unique)]

        return await asyncio.to_thread(_fetch)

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
        collection_name: str | None = None,
    ) -> None:
        """Stores a document's chunks - in the collection in use, unless a
        rebuild names the one it is filling."""
        labels = page_labels or [None] * len(chunks)
        parents = parent_keys or [None] * len(chunks)

        def _upsert() -> None:
            collection = self._collection(collection_name)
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
            collection = self._collection()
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
            collection = self._collection()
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
            where = Filter.by_property("document_id").equal(document_id)
            result = self._collection().data.delete_many(where=where)
            # A rebuild under way may already have copied this document.
            if self._rebuild_name is not None:
                self._collection(self._rebuild_name).data.delete_many(where=where)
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
            collection = self._collection()
            try:
                response = collection.query.near_vector(
                    near_vector=query_vector,
                    limit=top_k,
                    filters=self._scope_filter(workspace_id, conversation_id),
                    return_properties=_RETURN_PROPERTIES,
                    return_metadata=MetadataQuery(distance=True),
                )
            except WeaviateQueryError as exc:
                if _DIMENSION_MISMATCH not in str(exc):
                    raise
                # The embedding model was changed and the index not yet rebuilt:
                # keyword search still works, so don't fail the whole answer.
                logger.warning(
                    "VECTOR SEARCH skipped: the index was built with a different embedding model "
                    "- run Rebuild Index (%s)",
                    exc,
                )
                return []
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
            "BM25 SEARCH request: workspace_id=%s conversation_id=%s top_k=%d",
            workspace_id,
            conversation_id,
            top_k,
        )
        logger.debug("BM25 SEARCH query: %r", query_text)

        def _search() -> list[dict[str, object]]:
            collection = self._collection()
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
