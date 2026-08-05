from __future__ import annotations

from unittest.mock import patch

from app.core.config import Settings
from app.services.storage import S3Storage


def test_presign_post_uses_the_public_endpoint_not_the_internal_one() -> None:
    """Presigned URLs are handed to the browser, which can't necessarily
    resolve the same endpoint the backend uses internally (e.g. a Docker
    service name) - see docs/DECISIONS.md."""
    settings = Settings(
        aws_endpoint_url="http://localstack:4566",
        aws_public_endpoint_url="http://localhost:4566",
    )

    with patch("app.services.storage.get_settings", return_value=settings):
        storage = S3Storage()

    presigned = storage.presign_post("uploads/doc-1/file.pdf", "application/pdf", 1024)

    assert presigned["url"].startswith("http://localhost:4566")


def test_ensure_bucket_uses_the_internal_endpoint() -> None:
    settings = Settings(
        aws_endpoint_url="http://localstack:4566",
        aws_public_endpoint_url="http://localhost:4566",
    )

    with patch("app.services.storage.get_settings", return_value=settings):
        storage = S3Storage()

    assert storage._client.meta.endpoint_url == "http://localstack:4566"
    assert storage._presign_client.meta.endpoint_url == "http://localhost:4566"
