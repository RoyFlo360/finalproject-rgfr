# syntax=docker/dockerfile:1.7
# One image serves both `api` and `web` (static UI assets). Each service runs a
# different command (see docker-compose.yml). No HEALTHCHECK here on purpose:
# one image serves two roles, so probes are declared per service in compose.
FROM python:3.14-slim

ENV UV_PROJECT_ENVIRONMENT=/opt/venv \
    UV_LINK_MODE=copy \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PATH="/opt/venv/bin:$PATH"

COPY --from=ghcr.io/astral-sh/uv:0.12.10 /uv /bin/uv

WORKDIR /srv/app

# Dependencies first, so editing application code never invalidates this layer.
COPY pyproject.toml uv.lock ./
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --group rerank --no-install-project

COPY src/ ./src/
COPY ui/ ./ui/
COPY prompts/ ./prompts/
COPY alembic/ ./alembic/
COPY alembic.ini ./
# The project build reads readme + license-files from pyproject.toml.
COPY README.md LICENSE NOTICE ./
COPY docker-entrypoint.sh ./
RUN chmod +x ./docker-entrypoint.sh

# Install the project itself (no deps: they are already in /opt/venv).
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --group rerank

EXPOSE 8000 8501
ENTRYPOINT ["./docker-entrypoint.sh"]
CMD ["uvicorn", "customs_rag.api.main:create_app", "--factory", "--host", "0.0.0.0", "--port", "8000"]
