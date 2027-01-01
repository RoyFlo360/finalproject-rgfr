# Architecture

**PACA — Product Analysis & Classification Agent** (package `customs_rag`).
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
| `observability` | `src/customs_rag/observability/` | structlog setup; events, trace sink | `shared` | implemented |
| `corpus` | `src/customs_rag/corpus/` | Ingestion pipeline; `dataset_snapshots`, `documents`, `chunks`, `corpus_lexicon`, `ingest_runs` | `shared` | implemented |
| `retrieval` | `src/customs_rag/retrieval/` | Query embedding, hybrid vector + lexical search, RRF fusion, optional rerank, rate filter path | `corpus` ports, `Embedder` | implemented |
| `classification` | `src/customs_rag/classification/` | Scope gate, query processing, grounded generation, confidence rubric, citations, guardrails, chat/review repositories | `retrieval` ports, `LLMClient` port | implemented |
| `api` | `src/customs_rag/api/` | FastAPI app factory, middleware, routers, error handlers | all modules | implemented (all routers and error handlers) |
| `ui` | `ui/` | Browser JS client (vanilla ES modules, no build step), Spanish copy | `api` over HTTP (CORS) | implemented |
| `evals` | `evals/` | Golden set, metrics, harness | module public contracts | implemented (threshold gate not yet run) |
| `prompts` | `prompts/` | All LLM prompt templates, Jinja2, versioned by directory | read by `shared` prompt loader | three use cases at v1 implemented |

### Files in the modules

- `shared`: `config.py` (`Settings`, `get_settings`), `database.py` (`Base`,
  `build_engine`, `build_session_factory`, `is_postgres_url`), `dependencies.py`
  (composition root), `exceptions.py` (domain exception hierarchy), `text.py`
  (`normalize_query`, `visible_length`, `strip_invisible`, `fold_text`),
  `prompt_loader.py` (`render`, `prompt_version`, `PromptNotFoundError`).
- `observability`: `logging.py` (`configure_logging`), `events.py` (`emit`),
  `trace_sink.py` (`NoopTraceSink`, `FakeTraceSink`, `PostgresTraceSink`),
  `agent_trace.py` (`AgentTraceSink`, `render_trace`, `finish_call`, `level_for_outcome`),
  `logfire.py` (`configure_logfire`, `LogfireTraceSink`, `redact_fields`, `wrap_with_logfire`),
  `usage_ledger.py` (`UsageLedger`), `metrics.py` (`compute_metrics`, `collect_metrics`).
- `api`: `main.py` (application factory, `CorrelationMiddleware`, CORS, lifespan
  auto-ingest), `deps.py`, `errors.py` (`register_error_handlers`), routers
  `health`, `classify`, `ingest`, `snapshot`, `chunks`, `trace`, `reviews`,
  `conversations`, `usage` (`GET /v1/usage`), `metrics` (`GET /v1/metrics`).
- `corpus`: `schemas.py` (chunk contract, drafts, reports,
  `REQUIRED_CHUNK_METADATA_KEYS`), `ports.py` (`Embedder`, `ChunkStore`,
  `CorpusReader`), `service.py` (`IngestionService`), `chunking.py`,
  `normalization.py`, `gir_parser.py`, `models.py` (`RagBase`),
  `fakes.py`, and `adapters/` (`extract_duckdb.py`, `store_postgres.py`,
  `embedder_openai.py`).
- `retrieval`: `ports.py` (`ScoredChunk`, `RetrievalResult`, `ChunkSearcher`,
  `Reranker`), `service.py` (`RetrievalService`), `fusion.py` (`rrf_fuse`),
  `rerank.py` (`CrossEncoderReranker`, `NoopReranker`, `build_reranker`),
  `fakes.py`, and `src/customs_rag/retrieval/adapters/postgres_searcher.py`
  (`PostgresChunkSearcher`).
- `classification`: `schemas.py` (request/response contract, conversations,
  reviews, trace), `ports.py` (`LLMClient`, `LLMResult`, `TraceSink`,
  `GateDecision`, `ToolCallRequest`, `AgentTurnResult`, `ToolCapableLLMClient`),
  `scope_gate.py`, `query_processing.py`, `confidence.py`,
  `guardrails.py`, `service.py` (`ClassificationService`),
  `llm_adapters.py` (`LiteLLMClient`), `repository.py`
  (`PostgresClassificationRepository`), `cache.py` (`CacheHit`, `NoopResponseCache`,
  `FakeResponseCache`, `RedisResponseCache`, `build_response_cache`, `bucket_for`,
  `bucket_tag`, `exact_key`; spec 018), `agent.py` (`ClassificationAgent`,
  `AgentOutcome`; spec 023), `tools.py` (`ToolRegistry`, `ToolOutcome`,
  `TOOL_SPECS`; spec 023), `models.py`, `fakes.py`.
- `prompts`: `prompts/scope_gate/v2/system.j2`, `prompts/scope_gate/v2/user.j2`
  (the classifier renders `v2`; `prompts/scope_gate/v1/` stays as history),
  `prompts/query_reformulation/v1/system.j2`, `prompts/query_reformulation/v1/user.j2`,
  `prompts/classification/v1/system.j2`, `prompts/classification/v1/user.j2`,
  `prompts/agent/v2/{system,user,repair}.j2` (spec 023; v2 since spec 024, v1 kept as history).
- `ui`: `ui/index.html`, `ui/app.css`, `ui/app.js`, `ui/api.js`,
  `ui/answer-view.js` (pure presentation helpers for the answer card:
  score bands, abstained headline, collapsed-row description; no DOM),
  `ui/prefs.js` (pure localStorage preference helpers; the «Probar ejemplo»
  chips default to off), and the PACA logo vectors `ui/paca-logo.svg` (full),
  `ui/paca-emblem.svg` (header mark), `ui/paca-favicon.svg` (browser icon).
- `ui_server.py` (repo-level `src/customs_rag/ui_server.py`): the `web` static
  server, `Cache-Control: no-store`, serves `ui/` for the `web` service and the
  CI `ui-smoke` job (spec 012).
- `evals`: `evals/golden_set.json`, `evals/run.py`, `evals/thresholds.json`,
  `evals/review_feedback.py` (review decisions → golden-set cases, spec 020).
- `scripts`: `scripts/ingest_snapshot.py`, `scripts/e2e_no_llm.py`,
  `scripts/check_contract.py`, `scripts/export_review_cases.py` (spec 020).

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
Module-boundary tests for `corpus`/`retrieval`/`classification` live in
`tests/maintainability/test_new_module_boundaries.py` and
`tests/maintainability/test_import_boundaries.py`.

## Ports and adapters

| Port (Protocol) | Module | Real adapter | Test fake |
| --- | --- | --- | --- |
| `Embedder` (`embed`, `name`, `dims`) | `corpus` | OpenAI `text-embedding-3-small`, 1536 dims, batches of 100 | deterministic `FakeEmbedder` |
| `ChunkStore` (runs, snapshots, replace/append chunks, swap, lexicon) | `corpus` | Postgres + pgvector store | in-memory store |
| `CorpusReader` (snapshot summary, chunk lookup, lexicon) | `corpus` | Postgres reader | in-memory reader |
| `ChunkSearcher` (`vector_search`, `lexical_search`, `rate_filter`) | `retrieval` | Postgres vector/lexical SQL | scripted `FakeSearcher` |
| `Reranker` (`rerank`, `name`) | `retrieval` | cross-encoder `cross-encoder/mmarco-mMiniLMv2-L12-H384-v1` (lazy import) or no-op | `FakeReranker`, no-op |
| `LLMClient` (`call_structured`) | `classification` | LiteLLM: `deepseek/deepseek-flash` primary, `gpt-6-luna` fallback, native `response_format: json_schema` | scriptable `FakeLLMClient` |
| `ToolCapableLLMClient` (`call_with_tools`) | `classification` | `LiteLLMClient.call_with_tools` (OpenAI-style `tools`, same routing and pricing; spec 023) | `FakeLLMClient` scripted `tool_script` turns |
| `ResponseCache` (`lookup`, `store`) | `classification` | `RedisResponseCache` (exact SHA-256 key + RediSearch semantic, spec 018) | `NoopResponseCache`, `FakeResponseCache` |
| `TraceSink` (`record`) | `classification` | Postgres `trace_events` sink; `AgentTraceSink` file; `LogfireTraceSink` (redacted export) | list-backed sink |
| `PromptLoader` (`render`, `prompt_version`) | `shared` | `src/customs_rag/shared/prompt_loader.py` over `prompts/` | real loader with `prompts_dir` override |

The port signatures that exist today are the pinned definitions in
`src/customs_rag/corpus/ports.py`, `src/customs_rag/retrieval/ports.py` and
`src/customs_rag/classification/ports.py`.

## Composition root

`src/customs_rag/shared/dependencies.py` is the single place shared singletons
are built. All factories are process singletons (cached, created on first use);
tests replace collaborators through `app.dependency_overrides` or a factory's
`cache_clear`. Implemented factories:

- `get_settings()` — `lru_cache`d `Settings` (reads repo-root `.env` plus env).
- `get_engine()` — one SQLAlchemy engine per `DATABASE_URL` (created on first use).
- `get_session_factory()` — session factory bound to the engine.
- `reset_engines()` — disposes and forgets cached engines (tests, settings change).
- `get_database_probe()`, `get_redis_probe()` — async probe callables used by
  `/v1/health/ready`.
- `get_corpus_store()`, `get_corpus_reader()`, `get_embedder()`,
  `get_ingestion_service()` — corpus adapters and the ingestion service.
- `get_llm_client()`, `get_reranker()`, `get_retrieval_service()`,
  `get_lexicon_provider()`, `get_trace_sink()` — retrieval and LLM wiring
  (`get_trace_sink` also wraps with `LogfireTraceSink` when a Logfire token is set).
- `get_classification_service()`, `get_classification_repository()` —
  classification pipeline and Postgres repository.
- `get_response_cache()`, `get_usage_ledger()`, `get_metrics_provider()` —
  response cache (spec 018), in-process usage ledger and metrics provider
  (spec 022).

Singletons matter: without them every request rebuilt `ClassificationService`
and the idempotency and scope-classifier caches were useless (see `AGENTS.md`
§7 gotcha 12).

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
   classification response body as `request_id` / `trace_id`).

Implemented routes: `GET /v1/health`, `GET /v1/health/ready`,
`POST /v1/classify`, `POST /v1/ingest`, `GET /v1/ingest/{id}`,
`GET /v1/ingest`, `GET /v1/snapshot`, `GET /v1/chunks/{id}`,
`GET /v1/trace/{trace_id}`, `POST /v1/reviews/{request_id}`,
`POST /v1/conversations`, `GET /v1/conversations`, `GET /v1/conversations/{id}`,
`POST /v1/conversations/{id}/messages`, `GET /v1/usage`, `GET /v1/metrics`.
See `rules/api.md` for the contract and
`docs/contract/ui-consumed-routes.json` for the 12 routes the UI consumes.

## Classification request path

```
HTTP POST /v1/classify
  -> router (parse ClassificationRequest, request_id, trace_id)
  -> ClassificationService.classify
       normalize -> visible-length >= 10 -> scope gate -> response cache lookup
       -> query reformulation -> retrieval (embed, vector + lexical, RRF, rerank | rate filter)
       -> grounded generation (ClassificationAgent tool loop when AGENT_ENABLED,
          spec 023; deterministic single call otherwise / on agent fallback)
       -> output guardrails -> confidence -> threshold
  -> ClassificationResponse (status answered | abstained | no_evidence)
```

The step-by-step flow, including refusals and the degradation matrix, is in
`docs/data-flows.md`; the gate and the rubric are in `docs/classification.md`.

## Ingestion path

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
| `web` | `customs-rag:local` (same tag) | `${WEB_PORT:-8501}` | `GET /` on the static server | `RUN_MIGRATIONS=false`; `python -m customs_rag.ui_server --port 8501 --directory /srv/app/ui` (`Cache-Control: no-store`, spec 012) |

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

The browser (product name **PACA**) loads the UI from the `web` origin and calls
the API directly at
`http://localhost:8000` (override via `?api=` or `window.CUSTOMS_API_BASE`).
Single user, local-only, no authentication; the API is bound to
loopback and the origin allow-list is explicit.

## Migrations and declarative bases

- `alembic/versions/0001_baseline.py` (`0001_baseline`) is empty; it exists so
  the entrypoint and CI have a chain to run.
- Two declarative bases by design: portable tables on `Base`
  (`src/customs_rag/shared/database.py`) and Postgres-only `Vector`/`JSONB`
  tables on the corpus `RagBase` (`src/customs_rag/corpus/models.py`), so SQLite
  tests stay compilable.
- Revisions: `0002_corpus` (snapshots, documents, chunks, lexicon,
  ingest runs), `0003_conversations` (chat, reviews, trace, request log; file
  `alembic/versions/0003_conversations_reviews_traces.py`), `0004_request_log_context`
  (file `alembic/versions/0004_request_log_context.py`: `request_log.query_text`,
  `request_log.result_code`). They are plain revisions chained after
  `0001_baseline`; the pgvector extension, the HNSW index
  and GIN indexes are created only on Postgres.

## What is not built yet

All items previously listed here are implemented (specs 016–022): prompt-injection
refusal in the scope gate, Logfire export, the Redis exact + semantic response
cache, the reranker enabled by default, review-decision feedback into the golden
set, the scheduled performance/mutation workflows and the usage ledger/metrics.
The Playwright `@ui` smoke runs in CI (`ui-smoke` job, headless Chromium;
`tests/ui/steps/test_ui_smoke.py`). `docker compose up` was verified on
2026-12-25 (four healthy services, auto-ingest 30,235 chunks);
`tests/test_docker_setup.py` pins the boundary as data. Not run in this host's
hermetic suite: a live Logfire export, a live Redis Stack round-trip, real
cross-encoder inference, the `@postgres` tests and the golden threshold gate.
