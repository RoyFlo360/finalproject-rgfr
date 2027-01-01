# Operations

Local development, container stack, migrations, ingestion and configuration.
M1–M11 are implemented: the app factory, health probes, compose stack, Alembic
migrations `0001_baseline` → `0002_corpus` → `0003_conversations` →
`0004_request_log_context`, the API
routers, the JS UI and the evals. `docker compose up --build` was verified on
this host on 2026-12-25: four services healthy, migrations applied, the mounted
snapshot auto-ingested on first start (30,235 chunks), `/v1/snapshot` 200. The
local workflow can also use a bundled Postgres + pgvector (see "Local Postgres +
pgvector").

## Local run

```bash
uv sync
uv run uvicorn customs_rag.api.main:create_app --factory --port 8000
```

Defaults need no external service: `DATABASE_URL=sqlite:///var/customs_rag.db`
(created on first use) and `REDIS_URL=redis://localhost:6379` (readiness fails
without Redis; liveness still passes). Copy `.env.example` to `.env` to
override.

Check the process:

```bash
curl http://localhost:8000/v1/health
curl http://localhost:8000/v1/health/ready
```

## Tests

```bash
uv run ruff check --no-cache .
uv run pytest -q
uv run pytest -q -m smoke
```

Hermetic by default: no network, no real database, no provider key. Opt-in
markers are skipped unless their prerequisite is set:

| Marker | Prerequisite |
| --- | --- |
| `postgres` | `TEST_DATABASE_URL` pointing at Postgres + pgvector |
| `real_data` | the arancel-mx snapshot on disk (`SNAPSHOT_PATH` or default) |
| `live_llm` | `RAG_LIVE_LLM=1` and a real provider key |
| `ui` | `PLAYWRIGHT_UI=1` and a running server |
| `performance` | none (hermetic; the scheduled `quality.yml` job runs `-m performance`) |

The current hermetic suite count is 856 tests (`uv run pytest -q` → 856 passed,
9 skipped; the skips are opt-in: 5 `@postgres` in
`tests/integration/test_migrations_0002.py`, 2 `@postgres` in
`tests/integration/test_postgres_store.py`, 1 `@postgres`/`@real_data` in
`tests/evals/test_golden_thresholds.py`, 2 `@ui` in
`tests/ui/steps/test_ui_smoke.py`). See `rules/qa.md`.

## CI job graph

`.github/workflows/ci.yml` runs on `push` (`main`, `final-proj-v1`),
`pull_request` and `workflow_dispatch`, one run per ref (`cancel-in-progress`),
top-level `contents: read`:

```
lint (ruff) ──┬── image (ghcr.io/royflo360/finalproject-rgfr:sha-<commit>)
              └── regression (hermetic pytest, no LLM) ──┬── smoke (mocked-LLM smoke, docs links, route contract)
                                                         └── ui-smoke (headless Chromium, PLAYWRIGHT_UI=1)
image + regression + smoke + ui-smoke ── image-verified (:verified, :latest on main)
```

- `lint` is the gate: nothing starts until `ruff check --no-cache .` passes.
- `image` starts as soon as `lint` passes, in parallel with the tests, and pushes
  an immutable tag per push (`sha-<full commit sha>`); only the image job has
  `packages: write` plus the gate that promotes it.
- `ui-smoke` runs `tests/ui/steps/test_ui_smoke.py` (`@ui`) in headless Chromium:
  `uv run playwright install --with-deps chromium`, `python -m customs_rag.ui_server
  --port 8501 --bind 127.0.0.1 --directory ui`, `PLAYWRIGHT_UI=1 UI_BASE_URL=http://127.0.0.1:8501
  uv run pytest -q -m ui`.
- `image-verified` needs every test job; when any fails it is skipped, the
  workflow fails, and the image is never promoted.
- `tests/test_ci_workflow.py` pins this graph as data.

Heavy or paid jobs (mutation, performance, live LLM, evals) are manual or
scheduled, never on every push. `.github/workflows/quality.yml` (spec 021) runs
the `performance` marker and the mutmut decision-logic scope on dispatch and a
weekly schedule.

## Local Postgres + pgvector

This host also has a bundled local Postgres
16.2 + pgvector 0.6.2 listening on `127.0.0.1:55432` as a second option alongside Docker (the compose stack is
verified). Point `.env` at it:

```bash
DATABASE_URL=postgresql+psycopg://postgres@127.0.0.1:55432/customs
```

To run `@postgres` tests or work against the real schema locally:

```powershell
$env:DATABASE_URL = "postgresql+psycopg://postgres@127.0.0.1:55432/customs"
$env:TEST_DATABASE_URL = "postgresql+psycopg://postgres@127.0.0.1:55432/customs_test"
uv run alembic upgrade head
uv run pytest -q -m postgres
```

(`$env:` is PowerShell; in bash use `export`.) `TEST_DATABASE_URL` is only read
by the test fixtures; the application never uses it. On a host with Docker, a
container works too:

```bash
docker run -d --name customs-pg -p 5432:5432 \
  -e POSTGRES_USER=customs -e POSTGRES_PASSWORD=customs -e POSTGRES_DB=customs \
  pgvector/pgvector:pg16
```

## Container stack

`docker compose up --build` starts four services:

| Service | Image | Published port | Healthcheck | Notes |
| --- | --- | --- | --- | --- |
| `postgres` | `pgvector/pgvector:pg16` | none | `pg_isready` | volume `postgres_data` |
| `redis` | `redis/redis-stack:7.4.0-v0` | none | `redis-cli ping` | RediSearch |
| `api` | `customs-rag:local` (built here) | `127.0.0.1:8000` | `GET /v1/health` | entrypoint runs migrations; mounts `./evals/logs_agent_trace:/srv/agent-traces` (spec 015) |
| `web` | `customs-rag:local` (same tag) | `${WEB_PORT:-8501}` | `GET /` | static UI server (`customs_rag.ui_server`, `Cache-Control: no-store`); `RUN_MIGRATIONS=false` |

Validate without starting: `docker compose config --quiet`. Docker Desktop
cannot start on every host (a `ProgramData` known-folder error was hit once on
this host); when the daemon is up, `docker compose up --build -d` builds
`customs-rag:local` (the Dockerfile copies `README.md`, `LICENSE`, `NOTICE` so
the `uv sync` project build succeeds), runs migrations in the entrypoint, and
ingests the snapshot on first start. The `api` service mounts the snapshot
directory read-only at `/srv/snapshots` (`SNAPSHOT_HOST_PATH`, default
`../arancel-mx/data`) and sets `SNAPSHOT_PATH=/srv/snapshots` plus
`AUTO_INGEST_ON_START` (compose toggle `DOCKER_AUTO_INGEST_ON_START`, default
true; a host `.env` `AUTO_INGEST_ON_START=false` does not shadow it). A first
start with an empty Postgres volume re-embeds the whole snapshot (~6 min, 30,235
OpenAI embedding calls); re-running the same snapshot is `unchanged`.
`tests/test_docker_setup.py` pins the boundary as data. The `api` service
overrides `DATABASE_URL` (`postgresql+psycopg://customs:customs@postgres:5432/customs`)
and `REDIS_URL` (`redis://redis:6379`); both publish no host port.
Every classification call writes one agent trace log file into
`evals/logs_agent_trace/` on the host (`./evals/logs_agent_trace:/srv/agent-traces`,
`AGENT_TRACE_LOG_DIR=/srv/agent-traces`); see `docs/observability.md`.
The `api` image installs the optional `rerank` dependency group
(`sentence-transformers` + CPU-only `torch`, spec 026) and caches the
cross-encoder weights on the `hf_cache` volume (`HF_HOME=/root/.cache/huggingface`,
about 470 MB downloaded on the first rerank). `uv sync --group rerank` does the
same on a host venv. `docker compose logs -f api` follows the API. `docker compose down` stops the
stack; add `-v` to remove the Postgres volume (and `hf_cache`).

## Migrations

- `alembic upgrade head` runs in the container entrypoint unless
  `RUN_MIGRATIONS=false` (the `web` service sets it). Locally:
  `uv run alembic upgrade head`. Alembic reads `DATABASE_URL` from `Settings`.
- `0001_baseline` is empty.
- `0002_corpus` creates `dataset_snapshots`, `documents`, `chunks`,
  `corpus_lexicon`, `ingest_runs`, extension `vector`, the HNSW index and the
  GIN indexes (Postgres only).
- `0003_conversations` (file `alembic/versions/0003_conversations_reviews_traces.py`)
  creates `conversations`, `conversation_messages`, `review_decisions`,
  `trace_events`, `request_log`. The revision id is `0003_conversations`
  (shortened: the 33-character file-derived id exceeded Alembic's
  `varchar(32)` `version_num` on Postgres).
- `0004_request_log_context` (file `alembic/versions/0004_request_log_context.py`)
  adds nullable `query_text` and `result_code` to `request_log` (spec 020).
- All revisions upgrade and downgrade cleanly; migration tests run on a
  temporary SQLite database, with Postgres-only DDL guarded so SQLite stays
  green. On local Postgres `alembic upgrade head` yields 11 tables.

## Ingestion

Implemented (spec 002). Two ways to run it:

- From the command line, against the configured `DATABASE_URL`:

  ```bash
  uv run python scripts/ingest_snapshot.py [--mode replace|append] [--dry-run] [--source PATH]
  ```

  `--dry-run` counts chunks without calling OpenAI. With real embeddings this
  script spends embedding money (`text-embedding-3-small`) outside the API.
  The reference run: `--mode replace` → status `completed`, `duration_ms`
  394289, 30,235 chunks (see `specs/002-corpus-ingestion.md`).
- From the API: `POST /v1/ingest` with multipart `files` and form
  `mode=replace|append` (default `append`). The pipeline runs synchronously in a
  worker thread and returns the final `IngestReport` with HTTP 201 (`run_id`,
  `status`, `mode`, counts, stages). A `.duckdb` upload runs the snapshot path.
- `GET /v1/ingest/{id}` returns the run report; `GET /v1/ingest?limit=20`
  returns recent runs; `GET /v1/snapshot` returns the active snapshot summary
  (404 when none).
- From the UI: the Admin Panel upload dropzone and «Iniciar ingesta» button,
  with the eight numbered stages and the run history.
- First start with `AUTO_INGEST_ON_START=true`: a background task runs the
  DuckDB snapshot in `SNAPSHOT_PATH` when no active snapshot exists. Failures
  are logged, never fatal. Default is `false`.
- A `.duckdb` upload in `replace` mode re-embeds the whole snapshot; re-running
  the same SHA-256 returns `status="unchanged"`.

## End-to-end check without chat-LLM calls

After ingestion, run the no-LLM end-to-end script against the real Postgres
corpus (real OpenAI embeddings for query vectors, `FakeLLMClient` for chat =
zero chat-provider cost):

```bash
uv run python scripts/e2e_no_llm.py
```

The reference run reported 22 checks passed, 0 failed. `scripts/check_contract.py`
checks the 12 UI-consumed routes against the OpenAPI schema.

Review feedback export (spec 020):

```bash
uv run python scripts/export_review_cases.py --output evals/review_candidates.json
uv run python scripts/export_review_cases.py --merge   # appends new ids to evals/golden_set.json
```

Heavy/paid jobs live in `.github/workflows/quality.yml` (spec 021, dispatch or
weekly schedule): `pytest -q -m performance` and `mutmut run` over the
`[tool.mutmut]` decision-logic scope. Live LLM tests stay manual
(`RAG_LIVE_LLM=1`).

## Settings

Loaded by `Settings` (`src/customs_rag/shared/config.py`) from the environment
and the repo-root `.env`. The full reference follows; `.env.example` carries
the common keys plus the compose keys `WEB_PORT` and `RUN_MIGRATIONS`.

| Variable | Default | Meaning |
| --- | --- | --- |
| `APP_ENV` | `development` | `development` / `staging` / `production` |
| `LOG_LEVEL` | `INFO` | log level |
| `APP_VERSION` | `0.1.0` | echoed by `/v1/health` and OpenAPI |
| `DATABASE_URL` | `sqlite:///var/customs_rag.db` | Postgres in compose |
| `REDIS_URL` | `redis://localhost:6379` | Redis stack in compose |
| `PROBE_TIMEOUT_SECONDS` | `2.0` | readiness probe timeout (0 < t ≤ 30) |
| `CORS_ALLOWED_ORIGINS` | `http://localhost:8501` | comma-separated origin allow-list; `*` rejected |
| `OPENAI_API_KEY` | empty | embeddings (and fallback LLM) provider key |
| `DEEPSEEK_API_KEY` | empty | primary LLM provider key |
| `SNAPSHOT_PATH` | `../arancel-mx/data` | directory holding the DuckDB snapshot (`arancel_mx.duckdb`, `manifest.json`, `official-sources.tar.gz`) |
| `EMBEDDING_MODEL` | `text-embedding-3-small` | embedding model |
| `EMBEDDING_BATCH_SIZE` | `100` | embedding batch (1..2048) |
| `EMBEDDING_DIMENSIONS` | `1536` | vector dimension |
| `INGEST_MAX_FILE_MB` | `200` | upload size cap |
| `INGEST_ALLOWED_EXTENSIONS` | `.duckdb,.csv,.pdf,.html,.htm,.docx,.json,.txt` | upload allow-list |
| `AUTO_INGEST_ON_START` | `false` | run snapshot ingestion on startup when no active snapshot |
| `RETRIEVAL_TOP_K` | `8` | final candidates |
| `RRF_K` | `60` | RRF constant |
| `RERANK_ENABLED` | `true` | enable cross-encoder rerank (spec 019; the `rerank` dependency group is installed in the image per spec 026; without it `reranker_unavailable` → no-op) |
| `RERANK_MODEL` | `cross-encoder/mmarco-mMiniLMv2-L12-H384-v1` | reranker model |
| `HNSW_EF_SEARCH` | `40` | per-query HNSW effort |
| `LLM_FAKE` | `false` | select the deterministic fake LLM (and fake embedder) for e2e without provider calls |
| `LLM_PRIMARY_MODEL` | `deepseek/deepseek-flash` | primary model |
| `LLM_FALLBACK_MODEL` | `gpt-6-luna` | fallback model |
| `LLM_TIMEOUT_SECONDS` | `60.0` | provider timeout |
| `LLM_MAX_OUTPUT_TOKENS` | `3000` | output cap |
| `ABSTENTION_THRESHOLD` | `0.70` | confidence threshold (0..1) |
| `SCOPE_GATE_ENABLED` | `true` | domain-scope gate on/off (off = development only) |
| `SCOPE_GATE_CLASSIFIER_ENABLED` | `true` | allow the tiny scope classifier for ambiguous rows |
| `SCOPE_GATE_MAX_TOKENS` | `256` | scope classifier output cap |
| `SCOPE_GATE_TIMEOUT_SECONDS` | `10.0` | scope classifier provider timeout |
| `MIN_QUERY_CHARS` | `10` | minimum visible characters |
| `MAX_QUERY_CHARS` | `2000` | maximum characters |
| `IDEMPOTENCY_CACHE_SIZE` | `256` | in-process idempotency entries |
| `PROMPT_VERSION` | `classify-v1` | prompt version echoed on responses |
| `AGENT_TRACE_LOG_ENABLED` | `true` | write one agent trace log file per classification call |
| `AGENT_TRACE_LOG_DIR` | `evals/logs_agent_trace` | agent trace log directory (relative to the repo root; compose sets `/srv/agent-traces`) |
| `AGENT_ENABLED` | `false` | bounded classification agent with read-only tools (spec 023); off keeps the deterministic pipeline |
| `AGENT_MAX_STEPS` | `6` | agent model turns per request (1..8) |
| `AGENT_MAX_TOOL_CALLS` | `6` | agent tool executions per request (1..12) |
| `AGENT_TIMEOUT_SECONDS` | `60.0` | agent loop wall-clock ceiling (1.0..60.0) |
| `AGENT_MAX_COST_USD` | `0.06` | per-request agent loop spend cap (0.001..0.10) |
| `AGENT_TOOL_TOP_K` | `8` | results returned by one search/list tool (1..10) |
| `AGENT_TOOL_RESULT_MAX_CHARS` | `6000` | text per evidence item returned by a tool (200..8000) |
| `AGENT_MAX_ARGUMENT_CHARS` | `300` | max length of any string tool argument (20..500) |
| `AGENT_STEP_MAX_TOKENS` | `3000` | output cap per agent LLM turn (100..4000) |
| `CACHE_ENABLED` | `true` | enable the Redis exact + semantic response cache (spec 018) |
| `CACHE_LOG_ONLY` | `false` | log semantic cache hits without returning them (calibration) |
| `SEMANTIC_CACHE_THRESHOLD` | `0.92` | semantic cache cosine threshold |
| `CACHE_TTL_SECONDS` | `86400` | cache entry TTL |
| `LOGFIRE_ENABLED` | `true` | enable guarded Logfire export (spec 017); off without a token |
| `LOGFIRE_TOKEN` | empty | Logfire token; empty disables export (no import, no export) |
| `LOGFIRE_SERVICE_NAME` | `paca` | Logfire service name |
| `PRICE_DEEPSEEK_FLASH_IN` | `0.15` | USD per 1M input tokens |
| `PRICE_DEEPSEEK_FLASH_OUT` | `0.60` | USD per 1M output tokens |
| `PRICE_GPT_6_LUNA_IN` | `0.10` | USD per 1M input tokens |
| `PRICE_GPT_6_LUNA_OUT` | `0.50` | USD per 1M output tokens |
| `PRICE_GPT_6_LUNA_CACHED_IN` | `0.01` | USD per 1M cached input tokens |
| `PRICE_EMBEDDING_PER_M` | `0.02` | USD per 1M embedding tokens |

Environment variables used by tooling and tests, not by `Settings`:

| Variable | Meaning |
| --- | --- |
| `TEST_DATABASE_URL` | Postgres + pgvector URL that enables `@postgres` tests |
| `RAG_LIVE_LLM` | set to `1` to enable `@live_llm` tests (real provider) |
| `PLAYWRIGHT_UI` | set to `1` to enable `@ui` tests against a running server |
| `WEB_PORT` | published `web` port in compose (default `8501`) |
| `RUN_MIGRATIONS` | entrypoint runs `alembic upgrade head` unless `false` |

## Health

- `GET /v1/health` — liveness, no dependency touched, returns `status`,
  `version`, `environment`.
- `GET /v1/health/ready` — `SELECT 1` and Redis `PING` within
  `PROBE_TIMEOUT_SECONDS`; 503 when either fails; never an LLM call.
- `GET /v1/rerank/status` — cross-encoder model load state (`disabled`,
  `pending`, `downloading`, `ready`, `unavailable`), byte progress and model
  name; the Admin Panel card polls it while the model is downloading
  (spec 027).

At API startup, when `RERANK_ENABLED=true` and `LLM_FAKE=false`, a background
thread prefetches the cross-encoder weights into the `hf_cache` volume
(`HF_HOME`) and loads the model, so the first classification request does not
pay the ~470 MB download. Failures are logged (`reranker_prefetch_failed`) and
the pipeline falls back to the fused order (spec 027).

Probes are per-service in `docker-compose.yml`; there is no `HEALTHCHECK` in the
`Dockerfile`.

## Endpoint reference

Implemented: `GET /v1/health`, `GET /v1/health/ready`, `POST /v1/classify`,
`POST /v1/ingest`, `GET /v1/ingest/{id}`, `GET /v1/ingest`, `GET /v1/snapshot`,
`GET /v1/chunks/{id}`, `GET /v1/trace/{trace_id}`,
`POST /v1/reviews/{request_id}`, `POST /v1/conversations`,
`GET /v1/conversations`, `GET /v1/conversations/{id}`,
`POST /v1/conversations/{id}/messages`, `GET /v1/usage`, `GET /v1/metrics`,
`GET /v1/rerank/status`.
Contract detail is in `rules/api.md`.

## Web UI

The `web` service serves `ui/index.html`: the production UI of **PACA — Product
Analysis & Classification Agent** (vanilla ES modules,
two tabs, Customs Helper and Admin Panel) is implemented in `ui/app.js`,
`ui/api.js`, `ui/answer-view.js`, `ui/prefs.js` and `ui/app.css`. The browser
title and top-bar lockup show **PACA** with the vector emblem
(`ui/paca-emblem.svg`), the Customs Helper empty state shows the full logo
(`ui/paca-logo.svg`), and the favicon is `ui/paca-favicon.svg`; `ui_server.py`
serves `.svg` as `image/svg+xml`. The OpenAPI `info.title` is
`PACA — Product Analysis & Classification Agent`. The API base
defaults to `http://localhost:8000`
and is overridden with `?api=` or `window.CUSTOMS_API_BASE`. Interface
preferences (theme, «Costos de la sesión», «Probar ejemplo») are persisted in
`localStorage` under `customsRagUi.v1`; the «Probar ejemplo» chips are off by
default and shown only when the Admin Panel toggle enables them. The UI was
verified
with headless Chrome against a stub API, and the abstained-card rendering was
verified in headless Chromium against the running compose stack. Locally the
Playwright `@ui` suite is skipped without `PLAYWRIGHT_UI=1`; in CI the `ui-smoke`
job runs it in headless Chromium.
