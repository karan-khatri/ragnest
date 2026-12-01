# RagNest

RagNest is a multi-tenant platform for ingesting documents, generating embeddings, and powering retrieval-augmented search over them.

## Quick start (Docker)

The whole stack - Postgres, LocalStack (S3/SQS), Weaviate, Ollama (local LLM + embeddings), the backend API, and the frontend - runs via Docker Compose. No manual installs. Models are the one thing you configure yourself (see below).

```bash
git clone https://github.com/karan-khatri/ragnest.git
cd agents-practice
docker compose up --build
```

Then open **http://localhost:3000**.

Migrations, the S3 bucket, the SQS queue and the Weaviate schema bootstrap themselves on backend startup. Data persists in named volumes. LocalStack's free edition keeps S3 only in memory, so `docker/localstack/persist-s3.sh` copies uploaded files into its volume and restores them on each start.

### Add your models

No model providers are preseeded, so chat and uploads return "The AI pipeline isn't configured yet" until an admin sets them up:

1. Register an account in the app, then make it an admin:
   ```bash
   docker compose exec backend python scripts/seed_admin.py you@example.com 'a-real-password'
   ```
2. Open **AI Pipeline** in the sidebar and add at least one LLM provider and one embedding provider.
3. Select them under **Set up the pipeline** and choose **Create pipeline**. A reranker is optional.

The provider name is free-form:

| Kind | Built-in names | Any other name |
|---|---|---|
| LLM | `ollama`, `grok` | OpenAI-compatible `/chat/completions` at the host URL |
| Embedding | `ollama`, `sentence_transformers`, `voyage` | OpenAI-compatible `/embeddings` at the host URL |
| Reranker | `cross_encoder`, `qwen3` (local), `voyage` (hosted) | not supported |

For local models, pull them into the bundled Ollama service first, for example:

```bash
docker compose exec ollama ollama pull llama3.2
docker compose exec ollama ollama pull mxbai-embed-large
```

For a hosted API, set the host URL including the version prefix (such as `https://api.example.com/v1`). If it needs a key, enter the **name** of an environment variable in "API key env var" and define that variable for the backend: in `.env` or your shell when running natively, or in the `backend.environment` list in `docker-compose.yml`. The key itself is never stored in the database.

To stop everything: `docker compose down` (add `-v` to also wipe all data and pulled models).

The sections below cover running the backend and frontend directly on your machine instead - useful for active development (hot reload, debugging, faster iteration), not required just to try the app out.

## What is included

- Application factory pattern
- Central settings management with `pydantic-settings`
- Versioned API router structure
- Health endpoint for readiness checks
- JWT authentication with per-user document scoping
- PDF ingestion pipeline: presigned S3 uploads, S3-event-driven SQS processing, configurable embedding providers, vector storage in Weaviate
- Chat with retrieval-augmented generation, streamed over SSE, with runtime-configurable model providers (Ollama, Grok or any OpenAI-compatible API)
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
docker compose up -d postgres localstack weaviate ollama
```

Don't run a bare `docker compose up` here, since that also starts the dockerized `backend`/`frontend`, which would collide with the ones you're about to run natively below. Then set up your models as described in "Add your models" above.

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
pytest   # needs no running services; it cannot reach your database, files or search index
```

### Continuous integration

The **CI** workflow ([.github/workflows/ci.yml](.github/workflows/ci.yml)) runs only when you start it, never on a push or pull request. On GitHub, open **Actions → CI → Run workflow**, choose the branch, and pick what to check: `all`, `backend` or `frontend`. Untick **Run the test suites** for the quicker checks only. With the GitHub CLI:

```bash
gh workflow run ci.yml --ref <branch> -f target=backend -f run_tests=false
```

The backend job runs `ruff`, the migration check, `mypy` (reported, but it doesn't fail the run) and `pytest`. The frontend job builds the app, type-checks it and runs `vitest`.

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
  -> extract text -> chunk -> embed each chunk (the pipeline's embedding model)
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

Embeddings come from whichever provider the AI pipeline selects (see "Add your models").

### 2. Configure

See `.env.example` for all settings (S3/SQS, Weaviate, Ollama, chunking, max upload size). Defaults match the `docker compose up` setup above.

### Large documents: Docling parsed ZIP

For large or complex PDFs, parse them with [Docling](https://github.com/docling-project/docling) outside the app, then upload both files on the **Documents** page:

1. Choose **Upload** and add the original PDF and its ZIP together (adding a ZIP sets **Parser** to **Docling (parsed ZIP)**). One ZIP goes with one PDF.
2. Or upload only the PDF with the Docling parser; it moves to **Needs parsed file**, and you click **Upload parsed ZIP** on that document later. The same button retries a failed document.

The ZIP holds one or more Docling JSON files (for example `part_*.json`); other files are ignored. If you parse the PDF in slices, page numbers must refer to the whole PDF. The PDF and the ZIP are each limited to 50 MB (`PDF_MAX_UPLOAD_MB` on the backend and `MAX_UPLOAD_SIZE_MB` in `frontend/features/documents/upload.ts`; change both). Attachments added inside a chat use the standard parser.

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

Selecting a document source under an answer opens that document in an in-app PDF reader, at the cited page with the retrieved passage highlighted (`GET /api/v1/pdfs/{id}/file` returns a short-lived link). Highlighting matches the passage against the page's text, so it can be partial where text was cleaned up during ingestion. Answers saved before this feature have sources that can't be opened.

With **Show citations** on, passages are numbered in the prompt and the model is asked to cite them. The answer's numbers open the cited passage, the cited sources are listed, and the rest are folded under **Also searched**. This relies on the model following the instruction; if an answer cites nothing, every retrieved source is listed.

### Switching models

Admins change the LLM, embedding model and reranker at runtime in **AI Pipeline** settings; no `.env` edit or restart is needed. Changing the embedding model requires rebuilding the index for existing documents (**Rebuild Index** on the Indexing tab). Standard documents are re-chunked and re-embedded; Docling documents keep their chunks and only get new vectors. The current index stays in use until the rebuild succeeds. Until you rebuild after changing the model, chat falls back to keyword search or ranks poorly. Supporting a new API protocol means one new adapter in `src/app/services/llm/` or `src/app/services/embeddings/` plus a branch in its factory.

## Monitoring

**AI Pipeline → Monitoring** (needs `platform.rag_settings.manage`) shows, for the last 24 hours, 7 or 30 days: questions answered and failed, answer times and the time of each step, tokens by model, document indexing, and recent errors. It reads the app's own database, so there is nothing extra to run. Question and indexing times are recorded from the day this was deployed; embedding and reranker token counts are estimates.

By default no question, answer or document text is stored with the model-call records or written to the logs. The logs still contain account emails and file names. To debug the pipeline, set `LLM_CALL_CAPTURE_TEXT=true` to store prompts and responses in the `llm_calls` table, and `LOG_LEVEL=DEBUG` to write them to `logs/rag_pipeline.log`. Both hold users' document text, and deleting a document doesn't remove it from them. An error message returned by a model provider is stored and logged at any setting, and could quote what was sent to it. With Docker Compose, add the variables to `backend.environment`.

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
