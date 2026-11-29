from __future__ import annotations

import pytest

from app.services.documents import create_document, get_document, update_status

pytestmark = pytest.mark.usefixtures("test_db")


@pytest.mark.parametrize("status", ["processing", "completed"])
async def test_a_retry_clears_the_previous_error(status: str) -> None:
    document = await create_document("book.pdf", "user-1", "workspace-1", parser="docling")
    await update_status(document.id, "failed", error_message="The uploaded file is not a valid zip")

    await update_status(document.id, status)

    stored = await get_document(document.id)
    assert stored is not None
    assert stored.error_message is None


async def test_a_failure_keeps_its_error_message() -> None:
    document = await create_document("book.pdf", "user-1", "workspace-1", parser="docling")

    await update_status(document.id, "failed", error_message="No Docling JSON found in the upload")

    stored = await get_document(document.id)
    assert stored is not None
    assert stored.error_message == "No Docling JSON found in the upload"
