# Operations

Local development, container stack and migrations.

## Local

```bash
uv sync
cp .env.example .env   # optional
uv run uvicorn customs_rag.api.main:create_app --factory --port 8000
```

Defaults: SQLite at `var/customs_rag.db` (created on first use), Redis at
`redis://localhost:6379` (readiness fails without it, liveness still passes).

## Tests

```bash
uv run ruff check .
uv run pytest -q
uv run pytest -q -m smoke
```

Hermetic: no network, no real database, no provider key. `postgres` marker
tests are opt-in with a real `TEST_DATABASE_URL`.

## Container stack

`docker compose up --build` starts four services:

| Service | Image | Published port |
| --- | --- | --- |
| `postgres` | `pgvector/pgvector:pg16` | none |
| `redis` | `redis/redis-stack:7.4.0-v0` | none |
| `api` | `customs-rag:local` (built here) | `127.0.0.1:8000` |
| `web` | `customs-rag:local` (same tag) | `${WEB_PORT:-8501}` |

Validate without starting: `docker compose config --quiet`.

## Migrations

`alembic upgrade head` runs in the container entrypoint unless
`RUN_MIGRATIONS=false` (the `web` service sets it). Locally:
`uv run alembic upgrade head`. The M1 baseline (`0001_baseline`) is empty;
domain tables arrive with their milestones.

## Health

- `GET /v1/health` — liveness, no dependency touched.
- `GET /v1/health/ready` — `SELECT 1` + Redis `PING` with
  `PROBE_TIMEOUT_SECONDS` (2 s); 503 when one fails; never an LLM call.

## Settings

See `.env.example` and the settings table in `README.md`.

## Status

PLANNED — not yet implemented: ingestion, retrieval, classification endpoints,
Logfire, trace persistence, production UI (M2–M12).
