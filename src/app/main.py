import asyncio
import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.router import api_router
from app.core.config import get_settings
from app.core.exceptions import register_exception_handlers
from app.core.logging import configure_logging
from app.db.migrations import run_migrations
from app.services.reranker import get_reranker
from app.services.sqs import get_queue
from app.services.storage import get_storage
from app.services.vector_store import get_vector_store
from app.workers.pdf_worker import PDFIngestionWorker

logger = logging.getLogger(__name__)


async def _bootstrap_infra() -> None:
    await asyncio.to_thread(run_migrations)

    storage = get_storage()
    queue = get_queue()
    vector_store = get_vector_store()

    await asyncio.to_thread(storage.ensure_bucket)
    await asyncio.to_thread(storage.put_bucket_cors)
    await asyncio.to_thread(queue.ensure_queue)
    await asyncio.to_thread(queue.allow_s3_to_send_messages, storage.bucket_arn())
    await asyncio.to_thread(storage.put_bucket_notification, queue.queue_arn())
    await asyncio.to_thread(vector_store.ensure_schema)
    # Loads (and on first run, downloads) the cross-encoder reranker model
    # eagerly, so the first real chat request isn't the one stuck waiting on it.
    await asyncio.to_thread(get_reranker)


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = get_settings()
    configure_logging(settings.log_level)
    try:
        await _bootstrap_infra()
    except Exception:
        logger.exception(
            "Could not fully initialize infrastructure (Postgres, S3/SQS at %s, Weaviate at %s) "
            "- is `docker compose up` running? The app may not function correctly until it is "
            "reachable.",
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
    # Auth uses a Bearer header (not cookies), so allow_credentials stays False —
    # that's also what makes allow_origins=["*"] valid per the CORS spec/browsers,
    # which otherwise reject a wildcard origin combined with credentialed requests.
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_credentials=False,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    app.include_router(api_router, prefix=settings.api_v1_prefix)
    return app


app = create_app()
