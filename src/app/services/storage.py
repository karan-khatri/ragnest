from __future__ import annotations

import asyncio
import logging
from datetime import datetime
from functools import lru_cache
from typing import Any

import boto3
from botocore.exceptions import ClientError

from app.core.config import get_settings

logger = logging.getLogger(__name__)


class ObjectMissingError(Exception):
    """The requested object (or the whole bucket) is not in storage."""


class S3Storage:
    def __init__(self) -> None:
        settings = get_settings()
        self._bucket = settings.s3_bucket_name
        self._client = boto3.client(
            "s3",
            endpoint_url=settings.aws_endpoint_url,
            region_name=settings.aws_region,
            aws_access_key_id=settings.aws_access_key_id,
            aws_secret_access_key=settings.aws_secret_access_key,
        )
        # Presigned URLs are handed to the browser, which can't necessarily
        # resolve the same endpoint the backend itself uses internally (e.g.
        # a Docker service name) - see presign_post().
        self._presign_client = boto3.client(
            "s3",
            endpoint_url=settings.aws_public_endpoint_url,
            region_name=settings.aws_region,
            aws_access_key_id=settings.aws_access_key_id,
            aws_secret_access_key=settings.aws_secret_access_key,
        )

    def ensure_bucket(self) -> None:
        try:
            self._client.head_bucket(Bucket=self._bucket)
        except ClientError:
            self._client.create_bucket(Bucket=self._bucket)
            logger.info("Created S3 bucket %s", self._bucket)

    def bucket_arn(self) -> str:
        return f"arn:aws:s3:::{self._bucket}"

    def put_bucket_cors(self) -> None:
        # The presigned POST upload goes directly from the browser to S3, never
        # through the FastAPI app, so the app's CORSMiddleware has no effect on
        # it - the bucket needs its own CORS rule or the browser blocks the
        # upload response before JS ever sees it.
        self._client.put_bucket_cors(
            Bucket=self._bucket,
            CORSConfiguration={
                "CORSRules": [
                    {
                        "AllowedOrigins": ["*"],
                        "AllowedMethods": ["GET", "PUT", "POST", "HEAD"],
                        "AllowedHeaders": ["*"],
                        # The range headers let the PDF reader fetch a large
                        # file in pieces instead of all at once.
                        "ExposeHeaders": ["ETag", "Accept-Ranges", "Content-Length", "Content-Range"],
                        "MaxAgeSeconds": 3000,
                    }
                ]
            },
        )

    def put_bucket_notification(self, queue_arn: str) -> None:
        self._client.put_bucket_notification_configuration(
            Bucket=self._bucket,
            NotificationConfiguration={
                "QueueConfigurations": [
                    {"QueueArn": queue_arn, "Events": ["s3:ObjectCreated:*"]},
                ]
            },
        )

    def presign_post(self, key: str, content_type: str, max_size_bytes: int) -> dict[str, Any]:
        return self._presign_client.generate_presigned_post(
            Bucket=self._bucket,
            Key=key,
            Fields={"Content-Type": content_type},
            Conditions=[
                {"Content-Type": content_type},
                ["content-length-range", 1, max_size_bytes],
            ],
            ExpiresIn=3600,
        )

    def presign_get(self, key: str, expires_in: int = 3600) -> str:
        """A link the browser can read the object with, valid for a limited time."""
        return self._presign_client.generate_presigned_url(  # type: ignore[no-any-return]
            "get_object",
            Params={"Bucket": self._bucket, "Key": key, "ResponseContentDisposition": "inline"},
            ExpiresIn=expires_in,
        )

    async def get_object_bytes(self, key: str) -> bytes:
        def _get() -> bytes:
            try:
                response = self._client.get_object(Bucket=self._bucket, Key=key)
            except ClientError as exc:
                if exc.response.get("Error", {}).get("Code") in ("NoSuchKey", "NoSuchBucket"):
                    raise ObjectMissingError(f"{key} is not in storage") from exc
                raise
            return response["Body"].read()  # type: ignore[no-any-return]

        return await asyncio.to_thread(_get)

    async def object_modified_at(self, key: str) -> datetime | None:
        """When the object was last written, or None if it isn't there."""

        def _head() -> datetime | None:
            try:
                response = self._client.head_object(Bucket=self._bucket, Key=key)
            except ClientError as exc:
                if exc.response.get("Error", {}).get("Code") in ("404", "NoSuchKey", "NoSuchBucket"):
                    return None
                raise
            return response["LastModified"]  # type: ignore[no-any-return]

        return await asyncio.to_thread(_head)

    async def delete_object(self, key: str) -> None:
        await asyncio.to_thread(self._client.delete_object, Bucket=self._bucket, Key=key)


@lru_cache
def get_storage() -> S3Storage:
    return S3Storage()
