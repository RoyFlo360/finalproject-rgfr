# customs-rag — quickstart

Mexican customs classification RAG (HS / LIGIE fracción / NICO). Decision support
for human review: the LLM is never the final decider. Every answer carries
citations, a confidence signal and an abstention path.

**Status:** M1 — repository skeleton. Only the health probes exist; the
classification pipeline, ingestion and web UI (M2–M12) are planned, not yet
implemented. See `plan.md`.

## Run locally

```bash
uv sync
uv run uvicorn customs_rag.api.main:create_app --factory --port 8000
```

Check:

```bash
curl http://localhost:8000/v1/health
curl http://localhost:8000/v1/health/ready
```

Defaults run on a laptop with no external service (SQLite file, no keys). Copy
`.env.example` to `.env` to override.

## Run with Docker

```bash
cp .env.example .env
docker compose up --build
```

- UI (placeholder until M10): http://localhost:8501
- API (loopback only): http://127.0.0.1:8000

## Tests and lint

```bash
uv run ruff check .
uv run pytest -q
uv run pytest -q -m smoke
```

Hermetic by default: no network, no provider key, no real database. Live LLM
tests are opt-in behind `RAG_LIVE_LLM=1` (M8+).

## Endpoints

| Method | Path | What |
| --- | --- | --- |
| GET | `/v1/health` | liveness, touches nothing |
| GET | `/v1/health/ready` | readiness: database + redis, 503 when one is down |

## Settings

| Variable | Default | Meaning |
| --- | --- | --- |
| `APP_ENV` | `development` | `development` / `staging` / `production` |
| `LOG_LEVEL` | `INFO` | log level |
| `DATABASE_URL` | `sqlite:///var/customs_rag.db` | Postgres in compose |
| `REDIS_URL` | `redis://localhost:6379` | Redis stack in compose |
| `CORS_ALLOWED_ORIGINS` | `http://localhost:8501` | comma-separated allow-list, never `*` |
| `PROBE_TIMEOUT_SECONDS` | `2.0` | readiness probe timeout |
| `OPENAI_API_KEY` | empty | embeddings provider (M5+) |
| `DEEPSEEK_API_KEY` | empty | primary LLM (M8+) |
| `WEB_PORT` | `8501` | published UI port (compose) |
| `RUN_MIGRATIONS` | `true` | entrypoint runs `alembic upgrade head`; `web` sets `false` |

## Documentation

- `plan.md` — approved scope and architecture.
- `specs/` — decision records, spec-first.
- `rules/` — prescriptive rules for changes.
- `docs/` — what the system is.
- `AGENTS.md` — orientation for the next agent.
