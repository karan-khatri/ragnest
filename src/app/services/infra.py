from __future__ import annotations

import asyncio

from app.services.sqs import get_queue
from app.services.storage import get_storage


async def ensure_messaging_infrastructure() -> None:
    """The bucket, the queue and the wiring between them. Run at startup, and
    again by the worker if the queue stops answering - a restarted local AWS
    emulator comes back without them."""
    storage = get_storage()
    queue = get_queue()
    await asyncio.to_thread(storage.ensure_bucket)
    await asyncio.to_thread(storage.put_bucket_cors)
    await asyncio.to_thread(queue.ensure_queue)
    await asyncio.to_thread(queue.allow_s3_to_send_messages, storage.bucket_arn())
    await asyncio.to_thread(storage.put_bucket_notification, queue.queue_arn())
