# ── Stage 1: dependency install ───────────────────────────────────────────────
FROM python:3.11-slim AS deps

WORKDIR /app

# System libs needed by cryptography / asyncpg / hiredis
RUN apt-get update && apt-get install -y --no-install-recommends \
    gcc libpq-dev libssl-dev && \
    rm -rf /var/lib/apt/lists/*

COPY backend/pyproject.toml backend/poetry.lock ./

RUN pip install --no-cache-dir poetry==1.8.3 && \
    poetry config virtualenvs.create false && \
    poetry install --only main --no-interaction --no-ansi


# ── Stage 2: runtime image ────────────────────────────────────────────────────
FROM python:3.11-slim AS runtime

# Non-root user for security
RUN addgroup --system yug && adduser --system --ingroup yug yug

WORKDIR /app

# Copy installed packages from deps stage
COPY --from=deps /usr/local/lib/python3.11 /usr/local/lib/python3.11
COPY --from=deps /usr/local/bin /usr/local/bin

# System runtime libs
RUN apt-get update && apt-get install -y --no-install-recommends \
    libpq5 && \
    rm -rf /var/lib/apt/lists/*

# Copy application source
COPY backend/ ./backend/

# Owned by non-root user
RUN chown -R yug:yug /app
USER yug

EXPOSE 8000

# Bind to the platform-provided PORT (Render injects $PORT; AWS uses 8000 by default).
# Single worker so APScheduler + background tasks (engine loop, chain refresh) run in
# one process — running --workers > 1 would duplicate every cron and feed connection.
CMD ["sh", "-c", "uvicorn services.yug_api.main:app --host 0.0.0.0 --port ${PORT:-8000} --workers 1 --loop uvloop --access-log"]
