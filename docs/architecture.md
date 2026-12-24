# Architecture (what exists now)

M1 skeleton only. The full target architecture is in `plan.md` §4.0; this
document describes what is implemented.

## Processes

- `api` — FastAPI application built by `create_app()` in
  `src/customs_rag/api/main.py`, served by uvicorn (`--factory`).
- `web` — static file server for `ui/index.html` (placeholder until M10).
- `postgres` — pgvector/pgvector:pg16; used by readiness probe.
- `redis` — redis/redis-stack; used by readiness probe.

## Modules present

| Module | Path | Contents |
| --- | --- | --- |
| `shared` | `src/customs_rag/shared/` | `config.py` (Settings), `database.py` (Base, engine builder), `dependencies.py` (composition root, probes), `exceptions.py` |
| `observability` | `src/customs_rag/observability/` | `logging.py` (structlog setup) |
| `api` | `src/customs_rag/api/` | `main.py` (app factory, CORS, correlation middleware), `src/customs_rag/api/routers/health.py` |
| `ui` | `ui/` | placeholder `index.html` |

Planned modules: `corpus`, `retrieval`, `classification`, `evals`, `prompts/`.

## Request path

1. `CorrelationMiddleware` assigns `X-Request-Id` / `X-Trace-Id` and binds them
   to structlog contextvars.
2. `CORSMiddleware` applies the allow-list from `CORS_ALLOWED_ORIGINS` (no
   wildcard, `GET`/`POST`, headers `content-type`, `idempotency-key`).
3. Router handles `/v1/health` (no dependency) or `/v1/health/ready`
   (injected probes).
4. Response echoes the correlation headers.

## Dependency rules

Enforced by `tests/maintainability/test_import_boundaries.py`: `shared` and
`observability` never import `api`; `api` only imports `shared`, `observability`
and `api`; no import-time I/O or module-level engines/clients.
