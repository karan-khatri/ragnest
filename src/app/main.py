import asyncio
import logging
import time
from contextlib import asynccontextmanager

import jwt
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from slowapi.middleware import SlowAPIMiddleware

from app.api.router import api_router
from app.core.config import enforce_production_safety, get_settings
from app.core.exceptions import register_exception_handlers
from app.core.logging import configure_logging
from app.core.rate_limit import limiter
from app.core.security import decode_token
from app.db.migrations import run_migrations
from app.db.session import bootstrap_lock
from app.services.permissions import seed_rbac_defaults
from app.services.rag_settings import load_runtime_settings
from app.services.reranker import get_reranker
from app.services.sqs import get_queue
from app.services.storage import get_storage
from app.services.vector_store import get_vector_store
from app.workers.pdf_worker import PDFIngestionWorker

logger = logging.getLogger(__name__)


def _caller_user_id(request: Request) -> str | None:
    """Best-effort caller identification for the request log line only - not
    an auth check (get_current_user still enforces that per-endpoint)."""
    auth_header = request.headers.get("authorization", "")
    if not auth_header.lower().startswith("bearer "):
        return None
    try:
        return decode_token(auth_header[7:], expected_type="access")
    except jwt.InvalidTokenError:
        return None


async def _bootstrap_infra() -> None:
    await asyncio.to_thread(run_migrations)
    # Must run after migrations (creates the tables they read) and before the
    # eager get_reranker() warmup below, which now reads runtime settings
    # instead of env-only Settings - see services/rag_settings.py. Locked so
    # two replicas booting at the same time can't both see their respective
    # singleton/unique rows as "missing" and both try to INSERT - see
    # db/session.py's bootstrap_lock().
    async with bootstrap_lock():
        await load_runtime_settings()
        await seed_rbac_defaults()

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
    # eagerly, so the first real chat request isn't the one stuck waiting on
    # it. get_reranker() is itself async now and threads its own heavy
    # construction internally - it must be awaited directly here, not passed
    # to asyncio.to_thread() (which would just create the coroutine without
    # ever running it).
    await get_reranker()


# Baseline hardening headers on every response. No Content-Security-Policy
# here deliberately: this is a JSON API, and the one HTML surface it serves
# (Swagger UI at /docs, dev-only - see create_app()) needs its own inline
# scripts to work, which a blanket CSP would break. No Strict-Transport-
# Security either - TLS termination happens in front of this app (a reverse
# proxy/load balancer in any real deployment), and that's the correct layer
# to own HSTS, not this process, which doesn't know if it's actually being
# reached over HTTPS.
_SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "strict-origin-when-cross-origin",
    "Permissions-Policy": "geolocation=(), camera=(), microphone=()",
}


async def _security_headers(request: Request, call_next):  # type: ignore[no-untyped-def]
    response = await call_next(request)
    for name, value in _SECURITY_HEADERS.items():
        response.headers.setdefault(name, value)
    return response


async def _log_requests(request: Request, call_next):  # type: ignore[no-untyped-def]
    """Logs every single HTTP request/response - method, path, caller (if
    identifiable from the bearer token), status, and duration. This is the
    catch-all: any endpoint that doesn't have its own explicit logging is
    still fully traceable through this line alone."""
    start = time.perf_counter()
    user_id = _caller_user_id(request)
    response = None
    try:
        response = await call_next(request)
        return response
    finally:
        duration_ms = (time.perf_counter() - start) * 1000
        logger.info(
            "%s %s -> %s (%.1fms) user=%s",
            request.method,
            request.url.path,
            response.status_code if response is not None else "ERROR",
            duration_ms,
            user_id or "anonymous",
        )


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = get_settings()
    configure_logging(settings.log_level, settings.log_dir)
    # Read by /api/v1/health (which is what the Docker healthcheck in
    # Dockerfile hits) - without this, a process whose bootstrap failed
    # (Postgres/S3/Weaviate unreachable, migrations didn't run) still
    # reports "healthy" to Docker, since _bootstrap_infra() below only logs
    # and swallows its own failure rather than crashing the process.
    app.state.bootstrap_ok = False
    try:
        await _bootstrap_infra()
        app.state.bootstrap_ok = True
    except Exception:
        logger.exception(
            "Could not fully initialize infrastructure (Postgres, S3/SQS at %s, Weaviate at %s) "
            "- is `docker compose up` running? The app may not function correctly until it is "
            "reachable.",
            settings.aws_endpoint_url,
            settings.weaviate_url,
        )
    finally:
        # Alembic's fileConfig() (inside run_migrations(), called from
        # _bootstrap_infra() above) reconfigures the *root* logger from
        # alembic.ini's own [logger_root] section - level=WARNING, a fresh
        # console-only handler - discarding the handlers set up above. Re-apply
        # our config last so it's what's actually in effect once the app starts
        # serving requests, regardless of whether bootstrap succeeded.
        configure_logging(settings.log_level, settings.log_dir)

    app.state.pdf_worker = PDFIngestionWorker()
    app.state.pdf_worker.start()
    yield
    await app.state.pdf_worker.stop()
    get_vector_store().close()


def create_app() -> FastAPI:
    settings = get_settings()
    enforce_production_safety(settings)
    is_dev = settings.app_env == "development"
    app = FastAPI(
        title=settings.app_name,
        debug=settings.app_debug,
        lifespan=lifespan,
        # Swagger UI/ReDoc/the raw OpenAPI schema are dev-only conveniences -
        # a real deployment shouldn't publish its full API surface (every
        # route, schema, and "try it out" form) to anyone who finds the URL.
        docs_url="/docs" if is_dev else None,
        redoc_url="/redoc" if is_dev else None,
        openapi_url="/openapi.json" if is_dev else None,
    )
    register_exception_handlers(app)
    app.state.limiter = limiter
    app.add_middleware(SlowAPIMiddleware)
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
    app.middleware("http")(_log_requests)
    app.middleware("http")(_security_headers)
    app.include_router(api_router, prefix=settings.api_v1_prefix)
    return app


app = create_app()
