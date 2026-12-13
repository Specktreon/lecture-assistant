# One image, three processes: api, ingest, worker (choose with the container command).
FROM python:3.12-slim-bookworm

COPY --from=ghcr.io/astral-sh/uv:0.13.12 /uv /uvx /bin/

ENV PYTHONUNBUFFERED=1 \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PROJECT_ENVIRONMENT=/opt/venv \
    UV_PYTHON_DOWNLOADS=never \
    PATH="/opt/venv/bin:$PATH"

WORKDIR /app

# The real recognizer is opt-in; default dev/CI images use the lightweight replay.
ARG INSTALL_WHISPER=false

# Dependencies first, so source edits do not invalidate this layer.
COPY pyproject.toml uv.lock ./
RUN --mount=type=cache,target=/root/.cache/uv \
    if [ "$INSTALL_WHISPER" = "true" ]; then \
      uv sync --locked --no-dev --no-install-project --extra whisper; \
    else \
      uv sync --locked --no-dev --no-install-project; \
    fi

COPY alembic.ini ./
COPY migrations ./migrations
# Admin tools such as seed_admin.py run in the container in production (ADR 0031).
COPY scripts ./scripts
COPY src ./src
RUN --mount=type=cache,target=/root/.cache/uv \
    if [ "$INSTALL_WHISPER" = "true" ]; then \
      uv sync --locked --no-dev --extra whisper; \
    else \
      uv sync --locked --no-dev; \
    fi

# .cache holds downloaded Whisper models; production mounts a volume there (ADR 0031).
RUN useradd --create-home --uid 10001 app \
    && mkdir -p /app/.data /home/app/.cache \
    && chown app:app /app/.data /home/app/.cache
USER app

EXPOSE 8000
CMD ["uvicorn", "lecture_assistant.entrypoints.api:create_app", "--factory", \
     "--host", "0.0.0.0", "--port", "8000", "--no-access-log"]
