# RagNest

RagNest is a multi-tenant platform for ingesting documents, generating embeddings, and powering retrieval-augmented search over them.

## Quick start (Docker)

The whole stack - Postgres, LocalStack (S3/SQS), Weaviate, Ollama (local LLM + embeddings), the backend API, and the frontend - runs via Docker Compose. No manual installs, no API keys, nothing to configure by hand.

```bash
git clone https://github.com/karan-khatri/ragnest.git
cd agents-practice
docker compose up --build
```

Then open **http://localhost:3000**.

**First run only:** an `ollama-init` service pulls every model the seeded registry needs (`llama3.2`, `qwen3:4b`, `gemma3`, and `qwen3.5` for chat, `mxbai-embed-large` for embeddings) - several GB across all five, so the first `docker compose up` can take a while depending on your connection. Everything runs fully locally through Ollama, no API keys needed. Everything else (migrations, the S3 bucket, the SQS queue, the Weaviate schema, the model registry) bootstraps itself automatically on backend startup. Subsequent runs are fast - models and the Postgres/Weaviate/LocalStack data all persist in named volumes, so nothing re-downloads or re-initializes.

To stop everything: `docker compose down` (add `-v` to also wipe all data and pulled models).

The sections below cover running the backend and frontend directly on your machine instead - useful for active development (hot reload, debugging, faster iteration), not required just to try the app out.

## What is included

- Application factory pattern
- Central settings management with `pydantic-settings`
- Versioned API router structure
- Health endpoint for readiness checks
- JWT authentication with per-user document scoping
- PDF ingestion pipeline: presigned S3 uploads, S3-event-driven SQS processing, local embeddings via Ollama, vector storage in Weaviate
- Chat with retrieval-augmented generation, streamed over SSE, with a pluggable LLM provider (Ollama or Grok today)
- Postgres persistence with Alembic migrations
- Test scaffold with `pytest`
- Code quality tooling with `ruff` and `mypy`

## Project layout

```text
src/
  app/
    api/
      v1/
    core/
    db/
    schemas/
    services/
    main.py
tests/
```

## Local development (without Docker)

Only the backend and frontend run natively here - the infra (Postgres, LocalStack, Weaviate, Ollama) is still easiest to run via Docker:

```bash
docker compose up -d postgres localstack weaviate ollama ollama-init
```

`ollama-init` pulls the required models once and exits (`docker compose ps` will show it as "Exited (0)" - that's expected, not a failure) - see "Quick start (Docker)" above for details. Don't run a bare `docker compose up` here, since that also starts the dockerized `backend`/`frontend`, which would collide with the ones you're about to run natively below.

1. Create and activate a virtual environment.
2. Install dependencies:

```bash
pip install -e .[dev]
```

If you delete `.venv`, create it again and rerun the install command above.

### Dependency workflow

- Add a new runtime dependency: add it under `[project.dependencies]` in `pyproject.toml`, then rerun `pip install -e .[dev]`.
- Add a new dev dependency: add it under `[project.optional-dependencies].dev`, then rerun `pip install -e .[dev]`.
- Remove a dependency: delete it from `pyproject.toml`, then rerun `pip install -e .[dev]`.

### Run and build

3. Run the service:

```bash
uvicorn app.main:app --reload --app-dir src --port 8123
```

To run without reload in a more production-like mode:

```bash
uvicorn app.main:app --app-dir src --port 8123
```

To build the package distribution:

```bash
python -m build
```

To install the built package and run it later, use the same `uvicorn` command above after installation.

4. Run tests:

```bash
pytest
```

### VS Code testing

This project is set up for pytest discovery in VS Code via `.vscode/settings.json`.
Open the Testing panel, and VS Code should discover tests from the `tests/` folder automatically.

### Frontend

```bash
cd frontend
pnpm install
pnpm dev
```

Open http://localhost:3000. The frontend talks to the backend at `NEXT_PUBLIC_API_BASE_URL` (defaults to `http://localhost:8123` - see `frontend/lib/api/client.ts` - override it in `frontend/.env.local` if your backend runs somewhere else). Run `pnpm test` for the frontend test suite, and `pnpm run generate:api-types` (with the backend running) to regenerate `frontend/lib/api/schema.d.ts` after changing any backend API schema.

## Authentication

Requests to `/pdfs/*` require a bearer token.

```bash
# 1. Register
curl -s -X POST http://localhost:8123/api/v1/auth/register \
  -H "Content-Type: application/json" \
  -d '{"email": "you@example.com", "password": "supersecret1"}'

# 2. Log in - form-encoded (username/password), not JSON, so Swagger UI's
#    "Authorize" button works out of the box (OAuth2 password flow)
curl -s -X POST http://localhost:8123/api/v1/auth/login \
  -d "username=you@example.com&password=supersecret1"
# -> { "access_token": "...", "refresh_token": "...", "token_type": "bearer" }
```

Use the returned `access_token` as `Authorization: Bearer <token>` on subsequent requests. `/auth/refresh` exchanges a refresh token for a new access token; `/auth/me` returns the current user.

## PDF ingestion + embeddings pipeline

Users upload PDFs (one at a time or in bulk), and the backend extracts text, chunks it, generates embeddings, and stores them for retrieval.

```
client --POST /api/v1/pdfs/presign--> backend (creates a Document row, status=pending)
       <--presigned upload url/fields--
client --PUT (direct)--> S3/LocalStack
S3 --ObjectCreated event--> SQS queue
PDFIngestionWorker (background task, long-polls SQS)
  -> validate real PDF magic bytes (rejects/deletes anything else)
  -> extract text -> chunk -> embed each chunk (Ollama, mxbai-embed-large)
  -> upsert vectors+metadata into Weaviate
  -> mark Document "completed" (or "failed")
client --GET /api/v1/pdfs/{document_id}--> status
```

### 1. Start infrastructure

```bash
docker compose up -d
```

This starts:
- **LocalStack** (`http://localhost:4566`) — emulates S3 (bucket storage) and SQS (the event queue). On app startup, the bucket, queue, and the S3→SQS event notification wiring are all created automatically if missing (a warning is logged, and the app still starts, if LocalStack isn't reachable).
- **Weaviate** (`http://localhost:8080`, gRPC on `50051`) — the vector store, configured with no built-in vectorizer (`DEFAULT_VECTORIZER_MODULE=none`) since the worker supplies vectors itself.

You also need a local [Ollama](https://ollama.com/) server running with the embedding model pulled:

```bash
ollama pull mxbai-embed-large
```

### 2. Configure

See `.env.example` for all settings (S3/SQS, Weaviate, Ollama, chunking, max upload size). Defaults match the `docker compose up` setup above.

### 3. Upload a PDF

```bash
# 1. Request a presigned upload URL (works for one filename or many, in a single call)
#    <access_token> is from POST /auth/login above
curl -s -X POST http://localhost:8123/api/v1/pdfs/presign \
  -H "Content-Type: application/json" \
  -H "Authorization: Bearer <access_token>" \
  -d '{"file_names": ["report.pdf"]}'
# -> { "data": [{ "document_id": "...", "upload_url": "...", "upload_fields": {...} }] }

# 2. Upload the file directly to S3/LocalStack using the returned url + fields
#    (every key in upload_fields becomes a form field; "file" must be last)
curl -s -X POST "<upload_url>" \
  -F "Content-Type=application/pdf" \
  -F "key=<key from upload_fields>" \
  -F "AWSAccessKeyId=<AWSAccessKeyId from upload_fields>" \
  -F "policy=<policy from upload_fields>" \
  -F "signature=<signature from upload_fields>" \
  -F "file=@report.pdf"

# 3. Poll status until processing finishes
curl -s http://localhost:8123/api/v1/pdfs/<document_id> \
  -H "Authorization: Bearer <access_token>"
```

A `Document` moves through `pending -> processing -> completed`, or `rejected` (not a real PDF) / `failed` (an error occurred during extraction/embedding/storage) with an `error_message`.

### Notes and simplifications

- No dead-letter queue — a failed processing job is marked `failed` and its SQS message is deleted (not retried).
- PDF validation is two-layered: the presigned upload restricts `Content-Type`/size at the S3 level, but the worker independently checks the real file bytes (`%PDF-` header) before processing, since the backend never sees the bytes before they land in S3.

## Chat / RAG

Once a document has finished processing (`status: completed`), you can chat with it. Every query is scoped to the caller's own documents.

```bash
# 1. Create a conversation
curl -s -X POST http://localhost:8123/api/v1/conversations \
  -H "Authorization: Bearer <access_token>"
# -> { "data": { "id": "<conversation_id>", ... } }

# 2. Send a message - streams back as Server-Sent Events
curl -s -N -X POST http://localhost:8123/api/v1/conversations/<conversation_id>/messages \
  -H "Content-Type: application/json" \
  -H "Authorization: Bearer <access_token>" \
  -d '{"content": "What does my document say about X?"}'
# -> event: stage
#    data: {"stage": "rewrite", "label": "Understanding your question…"}
#    event: stage
#    data: {"stage": "retrieve", "label": "Searching your documents…"}
#    event: stage
#    data: {"stage": "rerank", "label": "Ranking the best matches…"}
#    event: stage
#    data: {"stage": "generate", "label": "Generating your answer…"}
#    data: "partial "
#    data: "response "
#    data: "text..."
#    event: citations
#    data: [{"document": "policy.pdf", "page": 4, "section": "Authentication", "score": 0.94}]
#    data: [DONE]
#
# If generation itself fails server-side (e.g. the LLM request times out with
# zero tokens produced), an event: error line replaces the answer/citations:
#    event: error
#    data: {"message": "The model took too long to respond and timed out..."}
#    data: [DONE]

# 3. Fetch the full conversation (persisted user + assistant messages, citations included)
curl -s http://localhost:8123/api/v1/conversations/<conversation_id> \
  -H "Authorization: Bearer <access_token>"
```

Before any answer text, zero or more named `event: stage` lines mark pipeline progress (`rewrite` → `retrieve`/`rerank` → optionally `compress` → `generate` - `retrieve`/`rerank` are skipped for a translation request, which never runs retrieval; `compress` only appears when context compression is actually enabled). Each SSE `data:` line for the answer itself is a JSON-encoded string chunk (not raw text — this correctly handles chunks containing newlines). Exactly one named `event: citations` line is sent right before the end of the stream, carrying a JSON array of `{document, page, section, score}` objects for the chunks the answer was actually built from (empty array if none, e.g. for a translation request - see "Intent classification" below). If generation itself fails (e.g. an LLM request timing out with zero tokens ever produced), a named `event: error` line carrying `{message}` is sent instead of citations - generation runs in its own background task decoupled from the HTTP response (see `_run_pipeline` in `src\app\api\v1\endpoints\chat.py`), so a client disconnect never truncates or silently loses an in-progress answer, and a real generation failure is always surfaced as a named error event rather than going quiet. The stream always ends with a literal `data: [DONE]` regardless of success or failure.

### How it works

```
query --classify+rewrite (one LLM call)--> standalone query + intent + entities
standalone query --embed--> vector --intent-specific retrieval strategy--> candidate chunks
candidate chunks --rerank--> top-K chunks --citations + compress--> context
context + conversation history + query --> LLMProvider.stream_generate() --> streamed answer + citations
```

### Intent classification and retrieval strategies

Before retrieval, one LLM call (`_classify_and_rewrite` in `src/app/services/rag.py`) both rewrites the question into a standalone search query *and* classifies its intent, so a follow-up question only costs one extra round trip, not two. The intent then picks a retrieval strategy from `src/app/services/rag_retrieval.py` instead of always running the same fixed hybrid search:

| Intent | Retrieval strategy |
|---|---|
| `general` (fallback, or classification failure) | Hybrid dense + BM25, RRF-merged, default top-K - today's original behavior |
| `definition` | Dense-only (BM25 doesn't help with conceptual questions), narrow top-K |
| `specific_fact` / `calculation` | Hybrid, BM25 favored (exact terms/numbers matter); calculation also surfaces numeric-content chunks first |
| `list` | Hybrid, then near-duplicate chunks are dropped so top-K isn't wasted on redundant items |
| `summary` | Wider candidate pool, then chunks are bucketed by position in the document so coverage spreads out instead of clustering around one passage |
| `timeline` | Hybrid, then final ordering by a year extracted from each chunk's text |
| `comparison` | Retrieves separately per entity being compared, then interleaves results round-robin so no single entity dominates |
| `procedure` | After finding the best-matching chunks, fetches their immediate neighbors by chunk index so a step-by-step answer isn't missing a step, then orders by document position instead of relevance |
| `translation` | Skips retrieval entirely - no vector/BM25/rerank calls, no document context in the answer |

Every path still shares the same reranker and citation-building step; only what gets retrieved (and how the final set is ordered) changes.

### Switching LLM providers

Response generation goes through an abstract `LLMProvider` (`src/app/services/llm/`), so the backend that actually generates chat responses is a config change, not a code change:

| | `LLM_PROVIDER=ollama` (default) | `LLM_PROVIDER=grok` |
|---|---|---|
| Where it runs | Local, via your Ollama server | xAI's hosted API |
| Setup | `ollama pull llama3.2` (or whichever model you set `LLM_MODEL` to) | Get an API key from [console.x.ai](https://console.x.ai) |
| Required env vars | `LLM_PROVIDER=ollama`, `LLM_MODEL=llama3.2` | `LLM_PROVIDER=grok`, `LLM_MODEL=grok-4` (or another Grok model), `GROK_API_KEY=<your key>` |
| Cost | Free (your compute) | Pay per token via xAI |

To switch: update the relevant variables in `.env` and restart the app — no code changes needed. Adding a third provider later means one new file implementing `LLMProvider` in `src/app/services/llm/` plus one new branch in `get_llm_provider()` (`src/app/services/llm/__init__.py`); nothing in `services/rag.py` or the chat endpoint changes.

Note: embeddings (used for retrieval) are separate from chat generation and go through their own `EMBEDDING_PROVIDER` setting (`src/app/services/embeddings/`) — switching `LLM_PROVIDER` only changes which model writes the answer, not how documents are searched. Chunking (`CHUNKING_STRATEGY`) and reranking (`RERANKER_PROVIDER`, `RAG_RERANKER_MODEL`) are similarly independent config knobs - see `docs/DECISIONS.md` for the tradeoffs and caveats of each.

## Database (Postgres + Alembic)

The app uses Postgres (via `asyncpg`) with schema managed by Alembic migrations.

```bash
docker compose up -d postgres   # or see "Local development" above for the full infra set
```

Migrations apply automatically on app startup. To manage them manually:

```bash
# After changing a model in src/app/db/models.py
alembic revision --autogenerate -m "describe the change"

# Apply pending migrations without starting the app
alembic upgrade head
```

Tests use an isolated, per-test SQLite database (see `tests/conftest.py`) rather than Postgres, so the test suite never needs Docker running.
