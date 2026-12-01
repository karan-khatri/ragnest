from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict

# Never actually used as a real secret - see enforce_production_safety() below,
# which refuses to boot if this literal value survives into app_env != "development".
INSECURE_DEFAULT_JWT_SECRET = "insecure-dev-secret-change-me-in-any-real-deployment"


class Settings(BaseSettings):
    app_name: str = "RagNest"
    app_env: str = "development"
    # False by default, deliberately: Starlette's ServerErrorMiddleware shows
    # its full debug-traceback page for ANY unhandled exception whenever
    # debug=True is passed to FastAPI(...) - and it does this *before* even
    # checking whether a custom Exception handler is registered (see
    # register_exception_handlers() in core/exceptions.py), so that handler
    # is silently bypassed whenever this is True. A real deployment must
    # never run with this on - set APP_DEBUG=true locally only if you
    # specifically want browser-rendered tracebacks while developing;
    # logger.exception() already puts the full traceback in the server log
    # either way.
    app_debug: bool = False
    api_v1_prefix: str = "/api/v1"
    # Questions, answers and document text are logged only at DEBUG.
    log_level: str = "INFO"
    log_dir: str = "logs"
    # Whether the llm_calls table also keeps what was sent to a model and what
    # came back. Off by default: that is users' document text, readable through
    # GET /admin/llm-calls, and it is not removed when a document is deleted.
    # Turn on only while debugging - see services/llm_calls.py.
    llm_call_capture_text: bool = False
    database_url: str = "postgresql+asyncpg://postgres:postgres@localhost:5432/ragnest"

    aws_endpoint_url: str = "http://localhost:4566"
    # The URL the *browser* uses to reach the S3-compatible store for
    # presigned uploads (see S3Storage.presign_post). Only differs from
    # aws_endpoint_url when the backend runs somewhere the browser can't
    # resolve, e.g. Docker's internal network - see docker-compose.yml.
    aws_public_endpoint_url: str = "http://localhost:4566"
    aws_region: str = "us-east-1"
    aws_access_key_id: str = "test"
    aws_secret_access_key: str = "test"
    s3_bucket_name: str = "ragnest-files"
    sqs_queue_name: str = "ragnest-pdf-events"

    weaviate_url: str = "http://localhost:8080"
    weaviate_grpc_port: int = 50051
    weaviate_collection_name: str = "PdfChunk"

    # Default host for "ollama" providers that don't set their own base_url.
    # Which models exist is not configured here: admins register providers at
    # runtime (see services/rag_settings.py) and nothing is preseeded.
    ollama_base_url: str = "http://localhost:11434"

    pdf_max_upload_mb: int = 50
    chunk_size: int = 1000
    chunk_overlap: int = 200
    chunking_strategy: str = "char"  # "char" | "semantic"
    semantic_chunk_similarity_threshold: float = 0.6

    jwt_secret_key: str = INSECURE_DEFAULT_JWT_SECRET
    jwt_algorithm: str = "HS256"
    jwt_access_token_expire_minutes: int = 30
    jwt_refresh_token_expire_days: int = 30

    llm_temperature: float = 0.7
    llm_request_timeout_seconds: float = 3000.0
    rag_top_k: int = 5
    rag_candidate_pool_size: int = 40

    grok_api_key: str = ""
    grok_base_url: str = "https://api.x.ai/v1"

    # Voyage AI (MongoDB) embeddings - see services/embeddings/voyage.py.
    # The free tier allows ~3 requests/min, so set VOYAGE_MIN_INTERVAL_SECONDS=20
    # there; with a payment method on file it can stay 0.
    voyage_api_key: str = ""
    voyage_min_interval_seconds: float = 0.0
    voyage_batch_tokens: int = 6000

    # Web search fallback - see services/web_search.py. Off unless a provider is
    # chosen. min_score is compared with the reranker's best score (0-1 for the
    # default cross-encoder): below it, the web is searched as well.
    web_search_provider: str = "none"  # "none" | "duckduckgo" | "tavily"
    tavily_api_key: str = ""
    web_search_max_results: int = 3
    web_search_min_score: float = 0.15

    # Parent-section context: the best-ranked chunks are widened to their whole
    # section (when it fits the budget) before being sent to the LLM.
    parent_context_enabled: bool = True
    parent_context_max_chunks: int = 3
    parent_context_max_chars: int = 6000

    # extra="ignore": an existing .env may still carry settings that have since
    # been removed (LLM_PROVIDER, LLM_MODEL, ...) - those must not stop boot.
    model_config = SettingsConfigDict(
        env_file=".env", env_file_encoding="utf-8", case_sensitive=False, extra="ignore")


@lru_cache
def get_settings() -> Settings:
    return Settings()


def enforce_production_safety(settings: Settings) -> None:
    """Refuses to let the app start if it's clearly misconfigured for a real
    deployment - called once from create_app() (main.py), at import time, so
    a misconfigured container crashes immediately rather than serving
    forgeable JWTs. app_env defaults to "development" and is never set to
    anything else by any file in this repo (docker-compose.yml, .env.example)
    - a real deployment has to opt in by setting APP_ENV itself, at which
    point it must also set a real JWT_SECRET_KEY."""
    if settings.app_env != "development" and settings.jwt_secret_key == INSECURE_DEFAULT_JWT_SECRET:
        raise RuntimeError(
            "Refusing to start: APP_ENV is not 'development' but JWT_SECRET_KEY is still the "
            "insecure default. Set a real secret via the JWT_SECRET_KEY environment variable."
        )
