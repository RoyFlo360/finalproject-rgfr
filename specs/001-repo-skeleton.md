# 001 — Repository skeleton, config, health, container stack, CI (M1)

- **Status:** Implemented
- **Date:** 2026-12-24
- **Scope:** `pyproject.toml`, `src/customs_rag/`, `alembic/`, `alembic.ini`, `tests/`, `Dockerfile`, `docker-compose.yml`, `docker-entrypoint.sh`, `.dockerignore`, `.github/workflows/ci.yml`, `ui/` (placeholder), `README.md`, `LICENSE`, `NOTICE`, `.env.example`, `rules/development.md`, `docs/operations.md`, `docs/architecture.md`
- **Supersedes / Superseded by:** —

## Problem

The repository holds only planning documents, mockups, rules and a spec template.
There is no importable application package, no settings object, no health probes,
no container stack, no migration baseline and no CI. Every later milestone (M2+)
would otherwise invent its own layout, wiring and gates. M1 exists to make the
first seam real: the API process starts, answers liveness and readiness, is wired
from one composition root, runs under `docker compose` with the boundary of
`plan.md` §4.9, and is covered by lint, hermetic tests and documentation checks
in CI.

## Goals

- Python 3.14 package `customs_rag` under `src/customs_rag/`, installed with
  `uv`; `uv.lock` committed.
- One typed `Settings` object (pydantic-settings, `.env` aware) with defaults
  that run on a laptop with no external service.
- Dependency factories (`lru_cache`d, lazy) in one module; tests swap them with
  `app.dependency_overrides`.
- `GET /v1/health` (liveness, touches nothing) and `GET /v1/health/ready`
  (checks Postgres and Redis, 503 when one is down, never calls an LLM).
- CORS middleware with an explicit allow-list from settings, no wildcard,
  methods `GET`/`POST`, headers `content-type` and `idempotency-key`.
- Per-request `X-Request-Id` and `X-Trace-Id` correlation headers.
- `docker compose` stack: `postgres` (pgvector/pgvector:pg16), `redis`
  (redis/redis-stack:7.4.0-v0), `api` (loopback-published), `web` (public port,
  static assets, no migrations).
- One image, one `build:`, entrypoint runs `alembic upgrade head` unless
  `RUN_MIGRATIONS=false`; healthchecks live per service in compose, never in the
  Dockerfile.
- Alembic baseline revision that upgrades and downgrades cleanly; the schema
  tables arrive with their owning milestones.
- CI: lint (ruff), hermetic pytest (unit + integration + contract + docs check
  + container boundary), no real provider key, no network.
- Hygiene files: `LICENSE` (Apache-2.0), `NOTICE` (arancel-mx attribution),
  `.env.example`, `README.md`, `.dockerignore`.

## Non-goals

- No corpus ingestion, chunking, embeddings, retrieval or classification
  endpoints (M2–M9).
- No production JS UI: `ui/index.html` is a clearly marked placeholder served
  by `web`; the real client is M10.
- No LLM calls or LLM client adapter; provider key settings are optional fields
  only.
- No authentication, no Redis cache usage beyond the readiness probe, no
  Logfire integration.
- The baseline migration creates no domain tables and does not create the
  `vector` extension; those land with the schema they belong to.

## Design

**Package layout.** `src/customs_rag/` with the module names fixed by
`plan.md` §4.0. M1 creates only what it needs:

```text
src/customs_rag/
  __init__.py            version constant
  shared/
    config.py            Settings, get_settings, .env resolution
    database.py          Base, lazy engine/session helpers
    dependencies.py      composition root: get_settings, get_engine, get_redis,
                         get_database_probe, get_redis_probe
    exceptions.py        domain exception base + mapped HTTP errors
  observability/
    logging.py           structlog configuration (JSON in production)
  api/
    main.py              create_app() factory + middleware/CORS wiring
    routers/health.py    /v1/health, /v1/health/ready
ui/index.html            placeholder static page served by the web service
```

**App factory, not a module-level app.** `create_app()` is the only entry
point; `uvicorn customs_rag.api.main:create_app --factory` runs it. Building the
app at import time would read `.env` and violate "no import-time I/O".

**Settings.** `Settings` (pydantic-settings) resolves `.env` from the repository
root so cwd does not matter. Fields: `APP_ENV`, `LOG_LEVEL`, `APP_VERSION`,
`DATABASE_URL` (default `sqlite:///var/customs_rag.db` so a laptop and the
hermetic suite need no Postgres), `REDIS_URL`, `CORS_ALLOWED_ORIGINS`
(comma-separated; default `http://localhost:8501`), `PROBE_TIMEOUT_SECONDS`
(default 2.0), `OPENAI_API_KEY`, `DEEPSEEK_API_KEY` (optional). A validator
rejects `*` in `CORS_ALLOWED_ORIGINS`.

**Probes as injected callables.** `get_database_probe` and `get_redis_probe`
return callables with signature `() -> tuple[bool, str]`. The readiness route
depends on them, so tests override the dependency with fakes and never touch a
real DB or Redis. The real probes execute `SELECT 1` / `PING` with the timeout
from settings. The LLM is never probed.

**CORS.** `CORSMiddleware` is configured from `get_settings()` inside
`create_app()` with `allow_origins` from the allow-list,
`allow_credentials=False`, `allow_methods=["GET", "POST"]`,
`allow_headers=["content-type", "idempotency-key"]`. A non-listed origin gets
no `access-control-allow-origin` header.

**Correlation.** A small middleware assigns `req_<hex>` and `tr_<hex>` per
request, stores them on `request.state`, binds them to structlog contextvars and
echoes them as `X-Request-Id` / `X-Trace-Id` response headers. The response body
shape of `/v1/classify` will reuse these ids in M7.

**Health contract.** Liveness returns
`{"status": "healthy", "version": "...", "environment": "..."}` with 200 and
touches no dependency. Readiness returns
`{"status": "ready", "checks": {"database": {"ok": true, "detail": "ok"}, "redis": {"ok": true, "detail": "ok"}}}`
with 200, or the same body with `status: "not_ready"` and HTTP 503 when either
check fails. Detail is a short label (`ok` or the exception type name), never
a connection string or stack trace.

**Module boundaries.** `api` depends on `shared` and `observability`;
`observability` and `shared` depend on nothing in `api`. Maintainability tests
assert the import direction and that importing the package (with no `.env`)
does not connect to a database, Redis or the network.

**Container boundary.** `api` publishes `127.0.0.1:8000:8000` (loopback only);
`web` publishes `${WEB_PORT:-8501}:8501`; `postgres` and `redis` publish
nothing. One image (`customs-rag:local`) is built once on `api`; `web` and
`api` consume the same tag. Dockerfile has no `HEALTHCHECK`; compose declares
one per service. `web` sets `RUN_MIGRATIONS=false`.

**Why not module-level `app`.** The legacy repo used one; it reads `.env` at
import, which the plan forbids. A factory keeps imports side-effect free and
makes tests independent of host configuration.

**Why not create the full schema in the baseline.** A baseline that guesses
future tables would be superseded by every later milestone. It is an empty,
reversible initial revision; the first real migration lands with the tables.

## Contract

```
GET /v1/health
→ 200 {"status": "healthy", "version": "0.1.0", "environment": "development"}

GET /v1/health/ready
→ 200 {"status": "ready", "checks": {"database": {"ok": true, "detail": "ok"},
                                      "redis": {"ok": true, "detail": "ok"}}}
→ 503 {"status": "not_ready", "checks": {"database": {"ok": false, "detail": "OperationalError"},
                                          "redis": {"ok": true, "detail": "ok"}}}
```

Every response carries `X-Request-Id` and `X-Trace-Id`.

Environment variables (`.env.example`): `APP_ENV`, `LOG_LEVEL`, `DATABASE_URL`,
`REDIS_URL`, `CORS_ALLOWED_ORIGINS`, `PROBE_TIMEOUT_SECONDS`, `OPENAI_API_KEY`,
`DEEPSEEK_API_KEY`, `WEB_PORT`, `RUN_MIGRATIONS`.

## Tests

- Unit: Settings defaults, env overrides, CORS allow-list parsing and wildcard
  rejection, probe detail formatting.
- Integration: liveness 200; readiness 200 with both probes ok; 503 with DB
  down; 503 with Redis down; dependency overrides; CORS allowed vs non-allowed
  origin; correlation headers present and unique; 404 on unknown route; 405 on
  wrong method.
- Contract: response models validate; OpenAPI lists `/v1/health` and
  `/v1/health/ready`; route contract doc for UI-consumed routes is deferred to
  M10.
- Maintainability: import direction (`api` → `shared`/`observability`, never
  backwards); import with an empty environment performs no I/O; no module-level
  engine/Redis clients.
- Container boundary: compose invariants read as YAML/text (only `web` public,
  `api` loopback, one `build:`, no Dockerfile `HEALTHCHECK`, entrypoint runs
  alembic, `web` disables migrations, per-service healthchecks).
- Docs: Markdown links and folder indexes resolve; every spec is indexed in
  `docs/decisions.md`; planned-path allow-list entries are removed once the
  file exists.
- BDD: `tests/bdd/features/health.feature` tagged `@smoke` covering liveness and
  readiness.
- Migration: `alembic upgrade head` and `downgrade base` on a temporary SQLite
  database.
- CI: lint + pytest + docs check + compose config validation on ubuntu-latest.

## Verification

Commands run on Windows, Python 3.14.3, uv 0.12.10, Docker 29.9.2 / Compose v5.6.1, after `uv sync --all-groups` (exit 0):

- `uv run ruff check .` → `All checks passed!` (exit 0)
- `uv run pytest -q` → `65 passed, 1 warning in 2.01s` (exit 0)
- `uv run pytest -q -m smoke` → `4 passed, 61 deselected in 0.30s` (exit 0)
- `docker compose config --quiet` → exit 0 (compose file valid)
- Live uvicorn check (`uvicorn customs_rag.api.main:create_app --factory --port 8011`):
  - `GET /v1/health` → `200 {"status":"healthy","version":"0.1.0","environment":"development"}` with `X-Request-Id: req_9a31206b4e81925e`
  - `GET /v1/health/ready` → `503` (no Postgres/Redis running on the host, expected)

Test files: `tests/unit/test_config.py`, `tests/integration/test_health.py`,
`tests/integration/test_cors_correlation.py`, `tests/integration/test_migrations.py`,
`tests/contract/test_openapi_health.py`,
`tests/maintainability/test_import_boundaries.py`, `tests/test_docker_setup.py`,
`tests/test_docs_links.py`, `tests/bdd/steps/test_health_steps.py` (`tests/bdd/features/health.feature`, tagged `@smoke`).

Not verified:

- Real `docker compose up` (image build + stack start + Postgres/Redis readiness
  returning 200) has not been run; the boundary is verified as data and by
  `docker compose config --quiet`, and host readiness only returned 503 without services.
- CI workflow has not run on GitHub Actions (remote not reachable from this host).
- The warning in pytest output is Starlette's deprecation of `httpx` with
  `starlette.testclient`; informational.

## Follow-ups

- `scripts/check_contract.py` and `docs/contract/ui-consumed-routes.json`
  arrive with the endpoints the UI consumes (M10; health routes can seed it).
- Logfire, trace persistence and the usage ledger arrive with M11.
- `rules/api.md`, `rules/security.md`, `rules/qa.md`, `rules/closeout.md` are
  drafted as their subsystems land; `rules/development.md` lands here.
- Remove placeholder `ui/index.html` when M10 starts.
