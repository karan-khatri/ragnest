from __future__ import annotations

from unittest.mock import MagicMock, patch

import pytest
from weaviate.exceptions import WeaviateQueryError

from app.services.vector_store import WeaviateStore


def _fake_store() -> tuple[WeaviateStore, MagicMock]:
    fake_client = MagicMock()
    with patch("app.services.vector_store.weaviate.connect_to_custom", return_value=fake_client):
        store = WeaviateStore()
    # No rebuild has happened: the configured collection is the one in use.
    fake_client.alias.get.return_value = None
    return store, fake_client


async def test_upsert_chunks_stores_page_and_section_per_object() -> None:
    store, fake_client = _fake_store()
    fake_collection = MagicMock()
    fake_collection.batch.failed_objects = []
    fake_client.collections.get.return_value = fake_collection
    fake_batch = MagicMock()
    fake_collection.batch.dynamic.return_value.__enter__.return_value = fake_batch

    await store.upsert_chunks(
        "doc-1",
        "user-1",
        "workspace-1",
        None,
        "sample.pdf",
        ["chunk one", "chunk two"],
        [[0.1], [0.2]],
        [1, 2],
        ["Intro", None],
    )

    calls = fake_batch.add_object.call_args_list
    assert calls[0].kwargs["properties"]["page"] == 1
    assert calls[0].kwargs["properties"]["section"] == "Intro"
    assert calls[1].kwargs["properties"]["page"] == 2
    assert calls[1].kwargs["properties"]["section"] is None


async def test_upsert_chunks_raises_when_weaviate_silently_drops_a_failed_insert() -> None:
    store, fake_client = _fake_store()
    fake_collection = MagicMock()
    fake_failed_object = MagicMock(message="vector length mismatch")
    fake_collection.batch.failed_objects = [fake_failed_object]
    fake_client.collections.get.return_value = fake_collection
    fake_collection.batch.dynamic.return_value.__enter__.return_value = MagicMock()

    try:
        await store.upsert_chunks(
            "doc-1", "user-1", "workspace-1", None, "sample.pdf", ["chunk"], [[0.1]], [1], [None]
        )
        raised = False
    except RuntimeError as exc:
        raised = True
        assert "vector length mismatch" in str(exc)

    assert raised


async def test_fetch_chunks_by_document_filters_by_document_and_chunk_indices() -> None:
    store, fake_client = _fake_store()
    fake_collection = MagicMock()
    fake_obj = MagicMock()
    fake_obj.properties = {"document_id": "doc-1", "text": "neighbor", "chunk_index": 2}
    fake_obj.uuid = "uuid-1"
    fake_collection.query.fetch_objects.return_value = MagicMock(objects=[fake_obj])
    fake_client.collections.get.return_value = fake_collection

    results = await store.fetch_chunks_by_document("doc-1", [1, 2, 3])

    assert results == [{"document_id": "doc-1", "text": "neighbor", "chunk_index": 2, "id": "uuid-1"}]
    fake_collection.query.fetch_objects.assert_called_once()


async def test_fetch_chunks_by_document_returns_empty_list_for_no_indices() -> None:
    store, fake_client = _fake_store()

    results = await store.fetch_chunks_by_document("doc-1", [])

    assert results == []
    fake_client.collections.get.assert_not_called()


async def test_rebuild_collection_is_created_beside_the_one_in_use_and_clears_leftovers() -> None:
    store, fake_client = _fake_store()
    base = store._collection_name
    fake_client.collections.list_all.return_value = {base: None, f"{base}_0badc0de": None, "Other": None}
    fake_client.collections.exists.return_value = False

    name = await store.create_rebuild_collection()

    assert name.startswith(f"{base}_")
    # Only the abandoned rebuild goes; the index in use is not touched.
    fake_client.collections.delete.assert_called_once_with(f"{base}_0badc0de")
    assert fake_client.collections.create.call_args.args[0] == name


async def test_activating_a_rebuild_switches_the_alias_before_dropping_the_old_collection() -> None:
    store, fake_client = _fake_store()
    base = store._collection_name
    fake_client.alias.get.side_effect = [None, None, MagicMock(collection=f"{base}_new")]
    fake_client.collections.exists.return_value = True

    await store.activate_collection(f"{base}_new")

    fake_client.alias.create.assert_called_once_with(
        alias_name=f"{base}Active", target_collection=f"{base}_new"
    )
    fake_client.collections.delete.assert_called_once_with(base)


async def test_the_old_collection_survives_a_switch_that_did_not_happen() -> None:
    store, fake_client = _fake_store()
    fake_client.alias.get.return_value = None

    with pytest.raises(RuntimeError, match="Could not switch"):
        await store.activate_collection(f"{store._collection_name}_new")

    fake_client.collections.delete.assert_not_called()


async def test_discarding_never_drops_the_collection_in_use() -> None:
    store, fake_client = _fake_store()

    await store.discard_collection(store._collection_name)
    fake_client.collections.delete.assert_not_called()

    await store.discard_collection(f"{store._collection_name}_new")
    fake_client.collections.delete.assert_called_once_with(f"{store._collection_name}_new")


async def test_delete_also_reaches_a_rebuild_in_progress() -> None:
    store, fake_client = _fake_store()
    live, building = MagicMock(), MagicMock()
    live.data.delete_many.return_value = MagicMock(successful=1)
    fake_client.collections.get.side_effect = lambda name: building if name.endswith("_new") else live
    store._rebuild_name = f"{store._collection_name}_new"

    await store.delete_chunks_for_document("doc-1")

    live.data.delete_many.assert_called_once()
    building.data.delete_many.assert_called_once()


async def test_vector_search_returns_nothing_when_the_embedding_size_changed() -> None:
    store, fake_client = _fake_store()
    fake_collection = MagicMock()
    fake_collection.query.near_vector.side_effect = WeaviateQueryError(
        "vector lengths don't match: 768 vs 1024", "gRPC"
    )
    fake_client.collections.get.return_value = fake_collection

    assert await store.search("workspace-1", None, [0.1], 5) == []


async def test_vector_search_still_raises_other_query_errors() -> None:
    store, fake_client = _fake_store()
    fake_collection = MagicMock()
    fake_collection.query.near_vector.side_effect = WeaviateQueryError("shard is down", "gRPC")
    fake_client.collections.get.return_value = fake_collection

    with pytest.raises(WeaviateQueryError):
        await store.search("workspace-1", None, [0.1], 5)


async def test_delete_chunks_for_document_deletes_by_document_id_filter() -> None:
    store, fake_client = _fake_store()
    fake_collection = MagicMock()
    fake_collection.data.delete_many.return_value = MagicMock(successful=3)
    fake_client.collections.get.return_value = fake_collection

    await store.delete_chunks_for_document("doc-1")

    fake_collection.data.delete_many.assert_called_once()
    _, kwargs = fake_collection.data.delete_many.call_args
    assert "where" in kwargs


async def test_upsert_chunks_stores_page_label_and_parent_key() -> None:
    store, fake_client = _fake_store()
    fake_collection = MagicMock()
    fake_collection.batch.failed_objects = []
    fake_client.collections.get.return_value = fake_collection
    fake_batch = MagicMock()
    fake_collection.batch.dynamic.return_value.__enter__.return_value = fake_batch

    await store.upsert_chunks(
        "doc-1", "u", "w", None, "book.pdf", ["a", "b"], [[0.1], [0.2]], [20, 21], ["S", "S"],
        page_labels=["1", None], parent_keys=["s0001", "s0001"],
    )

    first, second = (c.kwargs["properties"] for c in fake_batch.add_object.call_args_list)
    assert (first["page_label"], first["parent_key"]) == ("1", "s0001")
    assert second["page_label"] is None


async def test_fetch_chunks_by_parent_returns_the_section_in_reading_order() -> None:
    store, fake_client = _fake_store()
    fake_collection = MagicMock()
    objects = []
    for index, uuid in ((2, "b"), (1, "a")):
        obj = MagicMock()
        obj.properties = {"chunk_index": index, "text": uuid}
        obj.uuid = uuid
        objects.append(obj)
    fake_collection.query.fetch_objects.return_value = MagicMock(objects=objects)
    fake_client.collections.get.return_value = fake_collection

    results = await store.fetch_chunks_by_parent("doc-1", "s0001")

    assert [r["text"] for r in results] == ["a", "b"]
