import asyncio
import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.api.router import api_router
from app.core.config import get_settings
from app.core.exceptions import register_exception_handlers
from app.core.logging import configure_logging
from app.db.base import Base
from app.db.models import Document  # noqa: F401 - required for metadata.create_all
from app.db.session import engine
from app.services.sqs import get_queue
from app.services.storage import get_storage
from app.services.vector_store import get_vector_store
from app.workers.pdf_worker import PDFIngestionWorker

logger = logging.getLogger(__name__)


async def _bootstrap_infra() -> None:
    storage = get_storage()
    queue = get_queue()
    vector_store = get_vector_store()

    await asyncio.to_thread(storage.ensure_bucket)
    await asyncio.to_thread(queue.ensure_queue)
    await asyncio.to_thread(queue.allow_s3_to_send_messages, storage.bucket_arn())
    await asyncio.to_thread(storage.put_bucket_notification, queue.queue_arn())
    await asyncio.to_thread(vector_store.ensure_schema)

    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = get_settings()
    configure_logging(settings.log_level)
    try:
        await _bootstrap_infra()
    except Exception:
        logger.exception(
            "Could not fully initialize infrastructure (S3/SQS at %s, Weaviate at %s) - "
            "is `docker compose up` running? Uploads/processing will fail until it is reachable.",
            settings.aws_endpoint_url,
            settings.weaviate_url,
        )

    app.state.pdf_worker = PDFIngestionWorker()
    app.state.pdf_worker.start()
    yield
    await app.state.pdf_worker.stop()
    get_vector_store().close()


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(
        title=settings.app_name,
        debug=settings.app_debug,
        lifespan=lifespan,
    )
    register_exception_handlers(app)
    app.include_router(api_router, prefix=settings.api_v1_prefix)
    return app


app = create_app()
