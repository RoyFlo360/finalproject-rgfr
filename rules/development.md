# Development rules

How to place code, wire dependencies and add a route. Prescriptive: a change
**must** follow these rules.

## 1. Layout

- Package root: `src/customs_rag/`. Tests: `tests/`.
- Modules (plan Â§4.0): `shared`, `observability`, `api`, `corpus`, `retrieval`,
  `classification`, `ui`, `evals`, `prompts/`. All are implemented (M1–M11);
  `corpus`, `retrieval` and `classification` follow the ports-and-adapters
  layout with `ports.py`, `schemas.py`, `fakes.py`, `adapters/` (or
  `llm_adapters.py`) and a Postgres `repository.py`.
- One-way imports: `api` â†’ modules; `classification` â†’ `retrieval` â†’ `corpus`;
  `observability` and `shared` import nothing from `api` or feature modules;
  `corpus` never imports `retrieval` or `classification`. A module imports
  another only through its public surface (`schemas.py`, `ports.py`), never
  `adapters/`, `models.py` or `repository.py`.
- Inside a module: router = HTTP only, service = side effects, core = pure
  logic, repository/adapter = SQL or provider calls.

## 2. Settings

- All configuration lives in `Settings` (`src/customs_rag/shared/config.py`).
  No `os.getenv` in new code.
- New setting: field on `Settings`, entry in `.env.example`, row in `README.md`,
  mention in `docs/operations.md`, and a cap row in `rules/security.md` when
  it is a bound.
- `CORS_ALLOWED_ORIGINS` must stay an explicit allow-list; `*` is rejected by a
  validator.

## 3. Dependency factories

- Shared singletons are built only in `src/customs_rag/shared/dependencies.py`
  (`lru_cache`d, lazy) or a module's own composition entry wired from it.
- Never construct a client, engine or session inside a route body.
- Tests replace collaborators via `app.dependency_overrides` (or a factory's
  `cache_clear`).
- No import-time I/O: importing any module must not read `.env`, open a database
  or connect to the network. Heavy libraries are imported inside adapters.
- The composition root is the only place a real adapter replaces a fake.

## 4. Ports, adapters and fakes

- A volatile edge (provider, model, store, file format, trace vendor) is a
  core-owned `Protocol` in the module's `ports.py`, with the contract types it
  uses in `schemas.py` (or the module's `ports.py` for dataclasses such as
  `ScoredChunk`, `RetrievalResult`, `LLMResult`, `GateDecision`).
- Every port has at least one real adapter (under `adapters/`, or named
  `*_adapters.py` for the LLM) and one deterministic fake in the module's
  `fakes.py`. The default suite uses fakes only.
- Fakes are pinned and scriptable: `FakeEmbedder` (hash-seeded unit vectors,
  records batch calls), an in-memory chunk store, `FakeSearcher` (scripted
  hits, records calls), `FakeReranker`, `FakeLLMClient` (dispatches on
  `schema_name`, counters, `script`, `raise_on`) and a fake classification
  repository. A fake must not import a real provider or a heavy library.
- Adapters take their configuration explicitly (settings, model, key) and are
  constructed only in the composition root.
- A module with no volatile edge (`shared`, `api`, `observability`) stays
  plain layered code; do not add ports there.

## 5. App factory and routes

- `create_app()` in `src/customs_rag/api/main.py` is the only entry point;
  run with `uvicorn customs_rag.api.main:create_app --factory`.
- Routers do HTTP only: parse, inject dependencies, call a service, map domain
  exceptions to status codes. A service never raises `HTTPException`.
- Every route declares `response_model`. Request/response schemas live beside
  the route or in the owning module's `schemas.py`.
- Request schemas with a fixed contract use `extra="forbid"`.
- Errors return a fixed user message + logged cause; never a stack trace,
  provider body or secret. Error handlers live in the API error module and are
  registered in `create_app()`; see `rules/api.md`.
- Every response carries `X-Request-Id` and `X-Trace-Id` (middleware in
  `src/customs_rag/api/main.py`).

## 6. Error mapping contract

Services raise the domain exceptions from `src/customs_rag/shared/exceptions.py`;
the registered handlers map them:

| Exception | Status | Error code |
| --- | --- | --- |
| `QueryTooShortError(min_chars)` | 422 | `query_too_short` (`min_chars`) |
| `OutOfScopeError(reason_code)` | 422 | `out_of_scope` |
| `NotFoundError` | 404 | `not_found` |
| `DependencyUnavailableError`, `RetrievalUnavailableError`, `EmbedderError` | 503 | `dependency_unavailable` |
| `LLMUnavailableError` | 503 | `llm_unavailable` |
| `ValidationFailedError` (pipeline) | fails the ingest run; not an HTTP error body on classify | â€” |
| FastAPI `RequestValidationError` | 422 | `validation_error` (sanitised `details`, no input echo) |
| unhandled `Exception` | 500 | `internal_error` |

The body is always `{"error": {"code": "...", "message": "...", ...}}`. A new
domain exception lands with its mapping row here and in `rules/api.md`.

## 7. Prompts

- All prompt text lives under `prompts/<use_case>/<version>/<role>.j2`
  (`system.j2`, `user.j2`, ...), rendered only through
  `src/customs_rag/shared/prompt_loader.py` (`render(use_case, version, role, **ctx)`,
  `prompt_version(use_case, version)`), Jinja2 `StrictUndefined`, cached
  templates, lazy.
- No f-string, `+`, `%` or `.format()` prompt building in Python.
- A behavioural prompt change is a new version directory, not an edit to a
  shipped version; the call site passes the version and the response echoes
  `prompt_version` (`PROMPT_VERSION` for classification, `classify-v1`).

## 8. Health

- `/v1/health` touches no dependency. `/v1/health/ready` checks database and
  Redis with the probe timeout and returns 503 when one is down. Neither calls
  an LLM.
- Probes are injected callables (`() -> tuple[bool, str]`) overridden in tests.
- Probes live per service in `docker-compose.yml`, never in the Dockerfile.

## 9. Containers

- One image (`customs-rag:local`), one `build:` (on `api`); `web` reuses the tag.
- `api` publishes `127.0.0.1:8000` only; `web` publishes the public port;
  `postgres` and `redis` publish nothing.
- Entrypoint runs `alembic upgrade head` unless `RUN_MIGRATIONS=false`; `web`
  sets it to `false`.

## 10. Migrations

- Alembic config in `alembic.ini` + `alembic/env.py`; URL comes from `Settings`
  unless the caller sets `sqlalchemy.url`.
- One revision per schema change; `alembic upgrade head` and `downgrade` must
  pass on a temporary SQLite database in the suite. Postgres-only DDL (vector
  column, HNSW, GIN) is guarded so SQLite stays green.
- Migration revisions: `0001_baseline`, `0002_corpus` and `0003_conversations`
  (file `alembic/versions/0003_conversations_reviews_traces.py`). Revision ids
  must stay within 32 characters (Alembic `version_num` is `varchar(32)`).

## 11. Code style

- English code and docs; Spanish only for user-visible copy (UI strings, error
  messages, prompts).
- Type hints and one-line docstrings on public callables.
- Lazy heavy imports inside adapters; no module-level engine, client or
  connection.
- Ruff: `line-length = 100`, rules `E`, `F`, `W`, `I`, `B`, `UP`, `E501`
  ignored, `target-version = "py314"`.
- Never touch the reference projects (`../arancel-mx`,
  `../master_ai_engineering_lidr`) or the frozen mockups.

## 12. Evidence

- Before closing a change: `uv run ruff check --no-cache .`, `uv run pytest -q`,
  `uv run pytest -q -m smoke`, `docker compose config --quiet` when the
  container files changed, and the spec's Verification section updated with the
  commands and output. See `rules/qa.md` and `rules/closeout.md`.
