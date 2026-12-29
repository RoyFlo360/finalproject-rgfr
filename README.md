# PACA — Product Analysis & Classification Agent (customs-rag) — quickstart

PACA (Product Analysis & Classification Agent) is a Mexican customs classification
RAG (HS / LIGIE fracción / NICO). Decision support for human review: the LLM is
never the final decider. Every answer carries citations, a confidence signal and
an abstention path.

**Status:** M1–M11 implemented (specs 001–022, product named PACA — Product
Analysis & Classification Agent): ingestion, retrieval,
classification API with scope gate, prompt-injection refusal and abstention, chat
persistence, JS web UI, golden-set evals with review-feedback export, Logfire
export, Redis response cache, reranker default-on, scheduled quality workflows
and usage ledger/metrics. See `plan.md`.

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

- UI (Customs Helper + Admin Panel): http://localhost:8501
- API (loopback only): http://127.0.0.1:8000

On first start the API applies migrations and ingests the mounted snapshot
(`../arancel-mx/data`, override with `SNAPSHOT_HOST_PATH`); set
`DOCKER_AUTO_INGEST_ON_START=false` to skip that.

## Tests and lint

```bash
uv run ruff check --no-cache .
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
| POST | `/v1/classify` | stateless classification (answer contract, plan §4.11) |
| POST/GET | `/v1/conversations`, `/v1/conversations/{id}`, `/v1/conversations/{id}/messages` | chat persistence (plan §4.15) |
| POST/GET | `/v1/ingest`, `/v1/ingest/{id}`, `/v1/snapshot`, `/v1/chunks/{id}` | ingestion and corpus reads |
| POST/GET | `/v1/reviews/{request_id}`, `/v1/trace/{trace_id}` | reviewer decisions and traces |
| GET | `/v1/usage`, `/v1/metrics` | in-process usage ledger totals and aggregate metrics (spec 022) |

## Settings

| Variable | Default | Meaning |
| --- | --- | --- |
| `APP_ENV` | `development` | `development` / `staging` / `production` |
| `LOG_LEVEL` | `INFO` | log level |
| `DATABASE_URL` | `sqlite:///var/customs_rag.db` | Postgres in compose |
| `REDIS_URL` | `redis://localhost:6379` | Redis stack in compose |
| `CORS_ALLOWED_ORIGINS` | `http://localhost:8501` | comma-separated allow-list, never `*` |
| `PROBE_TIMEOUT_SECONDS` | `2.0` | readiness probe timeout |
| `OPENAI_API_KEY` | empty | embeddings provider |
| `DEEPSEEK_API_KEY` | empty | primary LLM |
| `SCOPE_GATE_MAX_TOKENS` | `256` | scope classifier output cap |
| `SCOPE_GATE_TIMEOUT_SECONDS` | `10.0` | scope classifier provider timeout |
| `RERANK_ENABLED` | `true` | cross-encoder rerank (optional `sentence_transformers`; no-op when absent) |
| `CACHE_ENABLED` | `true` | Redis exact + semantic response cache |
| `CACHE_LOG_ONLY` | `false` | log semantic cache hits without returning them |
| `LOGFIRE_ENABLED` | `true` | guarded Logfire export; off without a token |
| `LOGFIRE_TOKEN` | empty | Logfire token (empty disables export) |
| `WEB_PORT` | `8501` | published UI port (compose) |
| `RUN_MIGRATIONS` | `true` | entrypoint runs `alembic upgrade head`; `web` sets `false` |

## Documentation

- `plan.md` — approved scope and architecture.
- `specs/` — decision records, spec-first.
- `rules/` — prescriptive rules for changes.
- `docs/` — what the system is.
- `AGENTS.md` — orientation for the next agent.
