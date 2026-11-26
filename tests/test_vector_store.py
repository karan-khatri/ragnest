from __future__ import annotations

from unittest.mock import MagicMock, patch

from app.services.vector_store import WeaviateStore


def _fake_store() -> tuple[WeaviateStore, MagicMock]:
    fake_client = MagicMock()
    with patch("app.services.vector_store.weaviate.connect_to_custom", return_value=fake_client):
        store = WeaviateStore()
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


async def test_reset_collection_deletes_then_recreates_when_it_exists() -> None:
    store, fake_client = _fake_store()
    # First exists() check (inside the drop step) sees the old collection;
    # second (inside ensure_schema, after the delete) sees it's now gone.
    fake_client.collections.exists.side_effect = [True, False]

    await store.reset_collection()

    fake_client.collections.delete.assert_called_once_with(store._collection_name)
    fake_client.collections.create.assert_called_once()


async def test_reset_collection_skips_delete_when_collection_does_not_exist_yet() -> None:
    store, fake_client = _fake_store()
    fake_client.collections.exists.return_value = False

    await store.reset_collection()

    fake_client.collections.delete.assert_not_called()
    fake_client.collections.create.assert_called_once()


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
