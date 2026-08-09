FROM python:3.12-slim

WORKDIR /app

# Installed separately from src/ so dependency layers cache across source-only changes.
COPY pyproject.toml README.md ./
COPY src/ src/

RUN pip install --no-cache-dir .

# Migrations run at startup (see app/main.py's lifespan -> run_migrations()),
# which locates alembic.ini as a sibling of src/ - see db/migrations.py.
COPY alembic.ini ./
COPY alembic/ alembic/

# One-off admin/maintenance scripts, run via `docker compose exec backend
# python scripts/<name>.py` - not part of the running app itself.
COPY scripts/ scripts/

EXPOSE 8123

HEALTHCHECK --interval=10s --timeout=5s --start-period=30s --retries=5 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://localhost:8123/api/v1/health')" || exit 1

CMD ["uvicorn", "app.main:app", "--app-dir", "src", "--host", "0.0.0.0", "--port", "8123"]
