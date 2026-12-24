# Development rules

How to place code, wire dependencies and add a route. Prescriptive: a change
**must** follow these rules.

## 1. Layout

- Package root: `src/customs_rag/`. Tests: `tests/`.
- Modules (plan §4.0): `shared`, `observability`, `api`, `corpus`, `retrieval`,
  `classification`, `ui`, `evals`, `prompts/`. M1 creates only `shared`,
  `observability`, `api` and a placeholder `ui/`.
- One-way imports: `api` → modules; `classification` → `retrieval` → `corpus`;
  `observability` and `shared` import nothing from `api`. A module imports
  another only through its public surface, never `adapters/`, `models.py` or
  `repository.py`.

## 2. Settings

- All configuration lives in `Settings` (`src/customs_rag/shared/config.py`).
  No `os.getenv` in new code.
- New setting: field on `Settings`, entry in `.env.example`, row in `README.md`,
  mention in `docs/operations.md`.
- `CORS_ALLOWED_ORIGINS` must stay an explicit allow-list; `*` is rejected by a
  validator.

## 3. Dependency factories

- Shared singletons are built only in `src/customs_rag/shared/dependencies.py`
  (`lru_cache`d, lazy) or a module's own composition entry wired from it.
- Never construct a client, engine or session inside a route body.
- Tests replace collaborators via `app.dependency_overrides`.
- No import-time I/O: importing any module must not read `.env`, open a database
  or connect to the network. Heavy libraries are imported inside adapters.

## 4. App factory and routes

- `create_app()` in `src/customs_rag/api/main.py` is the only entry point;
  run with `uvicorn customs_rag.api.main:create_app --factory`.
- Routers do HTTP only: parse, inject dependencies, call a service, map domain
  exceptions to status codes. A service never raises `HTTPException`.
- Every route declares `response_model`. Request/response schemas live beside
  the route or in the owning module's `schemas.py`.
- Errors return a fixed user message + logged cause; never a stack trace,
  provider body or secret.
- Every response carries `X-Request-Id` and `X-Trace-Id` (middleware in
  `src/customs_rag/api/main.py`).

## 5. Health

- `/v1/health` touches no dependency. `/v1/health/ready` checks database and
  Redis with the probe timeout and returns 503 when one is down. Neither calls
  an LLM.
- Probes are injected callables (`() -> tuple[bool, str]`) overridden in tests.
- Probes live per service in `docker-compose.yml`, never in the Dockerfile.

## 6. Containers

- One image (`customs-rag:local`), one `build:` (on `api`); `web` reuses the tag.
- `api` publishes `127.0.0.1:8000` only; `web` publishes the public port;
  `postgres` and `redis` publish nothing.
- Entrypoint runs `alembic upgrade head` unless `RUN_MIGRATIONS=false`; `web`
  sets it to `false`.

## 7. Migrations

- Alembic config in `alembic.ini` + `alembic/env.py`; URL comes from `Settings`
  unless the caller sets `sqlalchemy.url`.
- One revision per schema change; `alembic upgrade head` and `downgrade` must
  pass on a temporary SQLite database in the suite.

## 8. Evidence

- Before closing a change: `uv run ruff check .`, `uv run pytest -q`,
  `docker compose config --quiet` when the container files changed, and the
  spec's Verification section updated with the commands and output.
