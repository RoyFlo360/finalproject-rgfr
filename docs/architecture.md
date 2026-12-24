# Architecture

What the system is and how its parts are wired. Scope and rationale live in
`plan.md` §4.0–§4.15; this document is the descriptive map.

Status legend used below: **implemented** (exists in the repo now) and
**PLANNED — not yet implemented**.

## Style

- **Modular monolith at the system level.** One FastAPI process, one
  Postgres+pgvector database, modules that own their data and talk through
  explicit contracts with one-way dependencies. No network hops between modules.
- **Hexagonal (ports and adapters) applied selectively** inside the AI-facing
  modules `corpus`, `retrieval` and `classification`: a pure core, `ports.py`
  (Protocols) and adapters. Modules with no volatile edge (`shared`, `api`,
  `observability`) stay plain layered code.
- **Inside a module:** router = HTTP only, service = side effects, core = pure
  logic, repository/adapter = SQL or provider calls. A service never raises
  `HTTPException`; services raise domain exceptions that routers map.

## Modules

| Module | Location | Owns | Depends on | State |
| --- | --- | --- | --- | --- |
| `shared` | `src/customs_rag/shared/` | `Settings`, engine/session builders, composition root, domain exceptions, query-text helpers, prompt loader | nothing in the package | implemented (M1) |
| `observability` | `src/customs_rag/observability/` | structlog setup; events, trace sink (PLANNED) | `shared` | logging implemented; events and trace sink PLANNED |
| `corpus` | `src/customs_rag/corpus/` | Ingestion pipeline; `dataset_snapshots`, `documents`, `chunks`, `corpus_lexicon`, `ingest_runs` | `shared` | schemas and ports implemented (pinned); pipeline PLANNED |
| `retrieval` | `src/customs_rag/retrieval/` | Query embedding, hybrid vector + lexical search, RRF fusion, optional rerank, rate filter path | `corpus` ports, `Embedder` | ports implemented (pinned); service and adapters PLANNED |
| `classification` | `src/customs_rag/classification/` | Scope gate, query processing, grounded generation, confidence rubric, citations, guardrails, chat/review repositories | `retrieval` ports, `LLMClient` port | schemas and ports implemented (pinned); logic PLANNED |
| `api` | `src/customs_rag/api/` | FastAPI app factory, middleware, routers, error handlers | all modules | health router implemented; classify, ingest, conversations, reviews, trace, chunks routers and error handlers PLANNED |
| `ui` | `ui/` | Browser JS client (vanilla ES modules, no build step), Spanish copy | `api` over HTTP (CORS) | placeholder page implemented; full UI PLANNED |
| `evals` | (repo root, PLANNED) | Golden set, metrics, harness | module public contracts | PLANNED |
| `prompts` | `prompts/` | All LLM prompt templates, Jinja2, versioned by directory | read by `shared` prompt loader | three use cases at v1 implemented |

### Files that exist today

- `shared`: `config.py` (`Settings`, `get_settings`), `database.py` (`Base`,
  `build_engine`, `build_session_factory`, `is_postgres_url`), `dependencies.py`
  (composition root), `exceptions.py` (domain exception hierarchy), `text.py`
  (`normalize_query`, `visible_length`, `strip_invisible`, `fold_text`),
  `prompt_loader.py` (`render`, `prompt_version`, `PromptNotFoundError`).
- `observability`: `logging.py` (`configure_logging`).
- `api`: main application factory with `CorrelationMiddleware`, the health router.
- `corpus`: `schemas.py` (chunk contract, drafts, reports, `REQUIRED_CHUNK_METADATA_KEYS`),
  `ports.py` (`Embedder`, `ChunkStore`, `CorpusReader`).
- `retrieval`: `ports.py` (`ScoredChunk`, `RetrievalResult`, `ChunkSearcher`, `Reranker`).
- `classification`: `schemas.py` (request/response contract, conversations,
  reviews, trace), `ports.py` (`LLMClient`, `LLMResult`, `TraceSink`, `GateDecision`).
- `prompts`: `prompts/scope_gate/v1/system.j2`, `prompts/scope_gate/v1/user.j2`,
  `prompts/query_reformulation/v1/system.j2`, `prompts/query_reformulation/v1/user.j2`,
  `prompts/classification/v1/system.j2`, `prompts/classification/v1/user.j2`.
- `ui`: `ui/index.html` (placeholder).

## Dependency rules

Target direction (plan §4.0):

- `api` → any module; `classification` → `retrieval` → `corpus`; `observability`
  and `shared` are usable by every module; `shared` and `observability` import
  nothing from `api` or from feature modules.
- **No backwards edge:** `corpus` never imports `retrieval` or `classification`.
- A module imports another only through its public surface (`schemas.py`,
  `ports.py`), never `adapters/`, `models.py` or `repository.py`.
- A module owns its tables; other modules read only through the owning module's
  port or repository interface.
- No import-time I/O or network; heavy libraries (cross-encoder, PDF libraries)
  are imported inside adapters.
- Every port has at least one real adapter and one test fake; the default suite
  uses fakes only.

Enforced today by `tests/maintainability/test_import_boundaries.py`: `shared`
does not import `api` or `observability`; `observability` does not import `api`;
`api` imports only `shared`, `observability` and `api`; importing the app
factory creates no engine or file; no module-level engine or Redis client.
Module-boundary tests for `corpus`/`retrieval`/`classification` are PLANNED with
their implementations.

## Ports and adapters

| Port (Protocol) | Module | Real adapter (PLANNED unless noted) | Test fake (PLANNED unless noted) |
| --- | --- | --- | --- |
| `Embedder` (`embed`, `name`, `dims`) | `corpus` | OpenAI `text-embedding-3-small`, 1536 dims, batches of 100 | deterministic `FakeEmbedder` |
| `ChunkStore` (runs, snapshots, replace/append chunks, swap, lexicon) | `corpus` | Postgres + pgvector store | in-memory store |
| `CorpusReader` (snapshot summary, chunk lookup, lexicon) | `corpus` | Postgres reader | in-memory reader |
| `ChunkSearcher` (`vector_search`, `lexical_search`, `rate_filter`) | `retrieval` | Postgres vector/lexical SQL | scripted `FakeSearcher` |
| `Reranker` (`rerank`, `name`) | `retrieval` | cross-encoder `cross-encoder/mmarco-mMiniLMv2-L12-H384-v1` (lazy import) or no-op | `FakeReranker`, no-op |
| `LLMClient` (`call_structured`) | `classification` | LiteLLM: `deepseek/deepseek-flash` primary, `gpt-6-luna` fallback, native `response_format: json_schema` | scriptable `FakeLLMClient` |
| `TraceSink` (`record`) | `classification` | Postgres `trace_events` sink; no-op sink | list-backed sink |
| `PromptLoader` (`render`, `prompt_version`) | `shared` | `src/customs_rag/shared/prompt_loader.py` over `prompts/` | real loader with `prompts_dir` override |

The port signatures that exist today are the pinned definitions in
`src/customs_rag/corpus/ports.py`, `src/customs_rag/retrieval/ports.py` and
`src/customs_rag/classification/ports.py`.

## Composition root

`src/customs_rag/shared/dependencies.py` is the single place shared singletons
are built. Implemented factories:

- `get_settings()` — `lru_cache`d `Settings` (reads repo-root `.env` plus env).
- `get_engine()` — one SQLAlchemy engine per `DATABASE_URL` (created on first use).
- `get_session_factory()` — session factory bound to the engine.
- `reset_engines()` — disposes and forgets cached engines (tests, settings change).
- `get_database_probe()`, `get_redis_probe()` — async probe callables used by
  `/v1/health/ready`.

PLANNED — not yet implemented: lazy factories for the corpus store and reader,
embedder, LLM client, retrieval service, ingestion service, lexicon provider,
classification service, classification repository and trace sink. Tests replace
collaborators through `app.dependency_overrides` or a factory's `cache_clear`.

The app factory `create_app(settings=None)` in `src/customs_rag/api/main.py` is
the only entry point; it configures logging, mounts the middleware and includes
routers. `settings` defaults to `get_settings()`.

## Request path

1. `CorrelationMiddleware` assigns `request_id` (`req_` + 16 hex) and `trace_id`
   (`tr_` + 16 hex) per request, stores them on `request.state` and binds them
   to the structlog contextvars.
2. `CORSMiddleware` applies the allow-list from `CORS_ALLOWED_ORIGINS`
   (comma-separated, `*` rejected by a validator), `allow_credentials=False`,
   methods `GET` and `POST`, headers `content-type` and `idempotency-key`. An
   origin outside the list gets no `access-control-allow-origin` header.
3. The router handles the request: parse, inject dependencies, call a service,
   map domain exceptions.
4. The response echoes `X-Request-Id` and `X-Trace-Id` (also mirrored in the
   classification response body as `request_id` / `trace_id`, PLANNED).

Implemented route: `GET /v1/health` (liveness, no dependency touched) and
`GET /v1/health/ready` (readiness: database `SELECT 1` and Redis `PING` within
`PROBE_TIMEOUT_SECONDS`, 503 when either fails; never an LLM call).

PLANNED routes: `POST /v1/classify`, `POST /v1/ingest`, `GET /v1/ingest/{id}`,
`GET /v1/ingest`, `GET /v1/snapshot`, `GET /v1/chunks/{id}`,
`GET /v1/trace/{trace_id}`, `POST /v1/reviews/{request_id}`,
`POST /v1/conversations`, `GET /v1/conversations`, `GET /v1/conversations/{id}`,
`POST /v1/conversations/{id}/messages`. See `rules/api.md` for the contract.

## Classification request path (target)

```
HTTP POST /v1/classify
  -> router (parse ClassificationRequest, request_id, trace_id)
  -> ClassificationService.classify
       normalize -> visible-length >= 10 -> scope gate -> query reformulation
       -> retrieval (embed, vector + lexical, RRF, optional rerank | rate filter)
       -> grounded generation -> output guardrails -> confidence -> threshold
  -> ClassificationResponse (status answered | abstained | no_evidence)
```

The step-by-step flow, including refusals and the degradation matrix, is in
`docs/data-flows.md`; the gate and the rubric are in `docs/classification.md`.

## Ingestion path (target)

```
POST /v1/ingest  (files + mode)  or  AUTO_INGEST_ON_START
  -> IngestionService
       extract -> clean -> normalize -> validate -> reconcile -> chunk -> embed -> index
  -> IngestReport  (persisted in ingest_runs, snapshot rows in dataset_snapshots)
```

Stage detail is in `docs/pipeline.md`; the chunk contract is in
`docs/chunking.md`; the tables are in `docs/data-model.md`.

## Container view

`docker-compose.yml` defines four services from two images (one build):

| Service | Image | Published port | Healthcheck | Notes |
| --- | --- | --- | --- | --- |
| `postgres` | `pgvector/pgvector:pg16` | none | `pg_isready` | volume `postgres_data` |
| `redis` | `redis/redis-stack:7.4.0-v0` | none | `redis-cli ping` | RediSearch for the semantic cache |
| `api` | `customs-rag:local` (built here) | `127.0.0.1:8000` | `GET /v1/health` | depends on healthy postgres and redis; entrypoint runs `alembic upgrade head` |
| `web` | `customs-rag:local` (same tag) | `${WEB_PORT:-8501}` | `GET /` on the static server | `RUN_MIGRATIONS=false`; `python -m http.server --directory /srv/app/ui` |

- `Dockerfile` builds one image on `python:3.14-slim` with `uv`; no
  `HEALTHCHECK` instruction — probes live per service in compose because one
  image serves both roles.
- `docker-entrypoint.sh` runs `alembic upgrade head` unless
  `RUN_MIGRATIONS=false`, then `exec "$@"`.
- The `api` service overrides `DATABASE_URL` to
  `postgresql+psycopg://customs:customs@postgres:5432/customs`, `REDIS_URL` to
  `redis://redis:6379`, and loads `.env` when present.
- `.dockerignore` keeps `.env`, `.git/`, tests, docs, specs, rules and local
  state out of the image.

## Browser client and CORS

The browser loads the UI from the `web` origin and calls the API directly at
`http://localhost:8000` (override via `?api=` or `window.CUSTOMS_API_BASE`,
PLANNED). Single user, local-only, no authentication; the API is bound to
loopback and the origin allow-list is explicit.

## Migrations and declarative bases

- `alembic/versions/0001_baseline.py` (`0001_baseline`) is empty; it exists so
  the entrypoint and CI have a chain to run.
- Two declarative bases by design: portable tables on `Base`
  (`src/customs_rag/shared/database.py`) and Postgres-only `Vector`/`JSONB`
  tables on the corpus `RagBase` (PLANNED), so SQLite tests stay compilable.
- PLANNED revisions: `0002_corpus` (snapshots, documents, chunks, lexicon,
  ingest runs), `0003_conversations` (chat, reviews, trace,
  request log). Both are plain revisions chained after `0001_baseline`; the
  pgvector extension, the HNSW index and GIN indexes are created only on
  Postgres.

## What is not built yet

PLANNED — not yet implemented: ingestion pipeline and adapters, retrieval
service and adapters, classification logic and LLM adapter, the non-health
routers, error handlers, observability events/trace sink, Logfire export, the
production JS UI, evals and the UI, golden-set and mutation test suites. The
answer contract they implement is pinned in `src/customs_rag/classification/schemas.py`.
