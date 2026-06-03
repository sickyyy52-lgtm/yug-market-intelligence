FROM python:3.11-slim AS deps

WORKDIR /app

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    POETRY_VIRTUALENVS_CREATE=false

RUN apt-get update && apt-get install -y --no-install-recommends \
    gcc \
    libpq-dev \
    libssl-dev && \
    rm -rf /var/lib/apt/lists/*

COPY pyproject.toml poetry.lock ./

RUN pip install --no-cache-dir poetry==1.8.3 && \
    poetry install --only main --no-root --no-interaction --no-ansi

FROM python:3.11-slim AS runtime

RUN addgroup --system yug && adduser --system --ingroup yug yug

WORKDIR /app

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

COPY --from=deps /usr/local/lib/python3.11 /usr/local/lib/python3.11
COPY --from=deps /usr/local/bin /usr/local/bin

RUN apt-get update && apt-get install -y --no-install-recommends \
    libpq5 && \
    rm -rf /var/lib/apt/lists/*

COPY . .

RUN chown -R yug:yug /app
USER yug

EXPOSE 8000

CMD ["sh", "-c", "uvicorn services.yug_api.main:app --host 0.0.0.0 --port ${PORT:-8000} --workers 1 --loop uvloop --access-log"]
