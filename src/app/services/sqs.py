from __future__ import annotations

import asyncio
import json
import logging
from functools import lru_cache
from typing import Any

import boto3
from botocore.exceptions import ClientError

from app.core.config import get_settings

logger = logging.getLogger(__name__)


class SQSQueue:
    def __init__(self) -> None:
        settings = get_settings()
        self._queue_name = settings.sqs_queue_name
        self._client = boto3.client(
            "sqs",
            endpoint_url=settings.aws_endpoint_url,
            region_name=settings.aws_region,
            aws_access_key_id=settings.aws_access_key_id,
            aws_secret_access_key=settings.aws_secret_access_key,
        )
        self._queue_url: str | None = None

    def ensure_queue(self) -> str:
        try:
            response = self._client.get_queue_url(QueueName=self._queue_name)
            self._queue_url = response["QueueUrl"]
        except ClientError:
            response = self._client.create_queue(QueueName=self._queue_name)
            self._queue_url = response["QueueUrl"]
            logger.info("Created SQS queue %s", self._queue_name)
        return self._queue_url

    def queue_arn(self) -> str:
        attributes = self._client.get_queue_attributes(
            QueueUrl=self._queue_url, AttributeNames=["QueueArn"]
        )
        return attributes["Attributes"]["QueueArn"]  # type: ignore[no-any-return]

    def allow_s3_to_send_messages(self, bucket_arn: str) -> None:
        policy = {
            "Version": "2012-10-17",
            "Statement": [
                {
                    "Effect": "Allow",
                    "Principal": {"Service": "s3.amazonaws.com"},
                    "Action": "sqs:SendMessage",
                    "Resource": self.queue_arn(),
                    "Condition": {"ArnLike": {"aws:SourceArn": bucket_arn}},
                }
            ],
        }
        self._client.set_queue_attributes(
            QueueUrl=self._queue_url,
            Attributes={"Policy": json.dumps(policy)},
        )

    async def receive_messages(self) -> list[dict[str, Any]]:
        def _receive() -> list[dict[str, Any]]:
            response = self._client.receive_message(
                QueueUrl=self._queue_url,
                MaxNumberOfMessages=10,
                WaitTimeSeconds=20,
            )
            return response.get("Messages", [])  # type: ignore[no-any-return]

        return await asyncio.to_thread(_receive)

    async def delete_message(self, receipt_handle: str) -> None:
        await asyncio.to_thread(
            self._client.delete_message, QueueUrl=self._queue_url, ReceiptHandle=receipt_handle
        )


@lru_cache
def get_queue() -> SQSQueue:
    return SQSQueue()
