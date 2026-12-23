# Plan — Customs Classification RAG (Mexico)

Status: **approved** — all design questions closed, all §9 gaps adopted (2026-12-23); implementation starts at M1 / spec 001. (No application code written yet.)
Last updated: 2026-12-23

## 1. Purpose

Build a reproducible RAG system that supports Mexican customs classification
(HS / LIGIE fracción / NICO) over the authoritative dataset produced by the
`arancel-mx` repository. A user describes goods in natural language and the
system returns:

- candidate tariff codes with a plain-language **result**;
- the **why**: hierarchical context and the evidence chunks used, with the
  rule/heading/note that supports each step;
- a **confidence score** with a visible rationale, and an explicit
  **abstention** path when evidence is insufficient;
- **citations** to the exact source document (dataset version, record,
  source_document_id, source URL, SHA-256, page/section where available).

The system is **decision support for human review**: the LLM is never the final
decider or approver of a classification. Every answer carries citations, a
confidence signal and an abstention path, and a reviewer makes the decision.

## 2. Reference context (what we are building on)

### 2.1 `../master_ai_engineering_lidr` — the prior RAG project

Verified structure, patterns worth carrying over:

- **Stack**: Python 3.14, `uv`, FastAPI, SQLAlchemy + Alembic, PostgreSQL 16 with
  `pgvector`, Redis (optional), Streamlit as an HTTP-only client, pytest,
  structlog, Logfire, LiteLLM.
- **Ingestion** (`app/ingestion/`): catalog → loader → parser (`Parser` protocol +
  registry) → JSON-only clean/validate (`clean_and_validate` → `ValidationResult`
  with valid/quarantined/discarded) → optional pseudonymisation. Cleaning acts on
  raw records, never on rendered markdown.
- **Chunking** (`app/embedding_pipeline/chunking/`): `Chunker` ABC with
  `strategy_name`; 8 strategies (structural, fixed_size, recursive, semantic,
  sentence_window, hierarchical, contextual_retrieval, propositional). `Chunk`
  contract: `chunk_id`, `text`, `metadata`, `token_count`.
- **Embeddings**: OpenAI `text-embedding-3-small`, 1536 dimensions, batch 100.
- **Vector store** (`store/models.py`): `documents` 1–N `chunks`;
  `embedding Vector(1536)` nullable; `metadata JSONB` with GIN index; **HNSW**
  index `vector_cosine_ops` (m=16, ef_construction=128, ef_search=40 per query);
  FTS column `content_tsv` + GIN for lexical search.
- **Retrieval**: hybrid (vector + lexical) → Reciprocal Rank Fusion (k=60) →
  cross-encoder rerank → context assembler → grounding/hallucination gate.
- **Observability**: structlog events (`stage_done` / `stage_failed` with
  latency) and Pydantic Logfire (no-op without token). **No Sentry, no Langfuse,
  no OpenTelemetry, no Prometheus** in the legacy repo (verified by search).
- **Docs/rules split**: `docs/` descriptive, `rules/` prescriptive, `specs/`
  numbered session specs, `evals/` golden datasets + metrics.

### 2.2 `../arancel-mx` — the customs data product

Verified facts:

- **Domain**: hierarchy `hs2 → hs4 → hs6 → fraccion8 → nico10`; duties
  IGI (import) / IGE (export) with `*_text`, `*_kind`
  (`ad_valorem|exento|prohibida|especifica|compuesta|desconocida`) and
  `*_value`; validity dates; NOM requirements from Annex 2.4.1; national notes;
  full provenance.
- **DuckDB schema** (`src/arancel_mx/storage/duckdb.py`): `source_document`,
  `hs_code`, `tariff_fraction`, `nico`, `nico_version`, `nico_amendment*`,
  `tariff_rate`, `canonical_record`, `record_provenance`, `dataset_release`,
  `national_note*`, `nom_requirement`, `indicator_*`. Public views:
  `arancel_mx`, `arancel_mx_national_notes`, `arancel_mx_nom_requirements`,
  `arancel_mx_weighted_indicators`.
- **Reusable parsers** (`src/arancel_mx/parsers/`):
  - `workbooks.py` — XLSX/XLS (`probe_workbook`, `parse_ligie_workbook`,
    `parse_nico_workbook`, `parse_indicator_workbook`).
  - `nom_annex.py` — PDF Annex 2.4.1 (`read_annex_pages`, `parse_annex`,
    `requirement_rows`), mostly standalone.
  - `decrees.py` — PDF tables (`parse_decree_rows`, `parse_decree_pages`),
    standalone.
  - `documents.py` — LIGIE PDF hierarchy + national-notes HTML
    (`parse_ligie_pdf_hierarchy`, `parse_national_notes_html`).
  - `legal_operations.py` / `legal_tariff_operations.py` — legal operation
    extraction contract.
- **Pipeline stages to mirror** (`src/arancel_mx/pipeline/`, `domain/normalization.py`):
  capture → rate validity → corrections → parse → **assemble/validate hierarchy**
  (`hierarchy.py`) → **normalize** (`domain/normalization.py`: `normalize_code`,
  `parse_duty`, `consolidate_records`) → **resolve/reconcile**
  (`reconcile.py`, `legal_field_reconciliation.py`,
  `legal_nico_reconciliation.py`) → materialize DuckDB views → release.
- **Data snapshot (verified 2026-12-23)** in `../arancel-mx/data/`:
  - `arancel_mx.duckdb` (39,071,744 bytes), `arancel_mx.csv` (20,076,196),
    `arancel_mx.json` (40,371,577), `manifest.json` (23,488),
    `official-sources.tar.gz` (20,706,652), `SHA256SUMS`.
  - `dataset_version = 2026.12.23.r0001`, `schema_version = 2`
    (`effective_as_of = 2026-12-23`), `row_count = 26648`.
  - Levels in `arancel_mx`: hs2 97, hs4 1235, hs6 5619, fraccion8 8183,
    nico10 11514.
  - Auxiliary views: `arancel_mx_national_notes` (266 rows),
    `arancel_mx_nom_requirements` (3305 rows), `source_document` (11 rows).
  - **Description quality**: 11,393 of 26,648 rows have a description shorter
    than 25 characters (e.g. "Los demás."), so a node's code/description alone
    is weak; the hierarchy path and ancillary text are what make it retrievable.
- **No vector search anywhere** in that repo; the hybrid-search RFC is a spec
  only. **No labelled classification dataset** in the repo
  (`benchmark/classification.py` defines case/score contracts only).
- The `arancel-mx/AGENTS.md` constraints are **not** adopted as project law for
  this repo (user decision, 2026-12-23). We still keep its data-integrity
  practices: provenance, exact source identity, no invented facts, no
  "absence of a measure" inference from empty results.

## 3. Scope

### In scope
- New repo containing API, pipeline, retrieval/generation, Streamlit UI, Docker.
- **Ingestion update path**: drop a new DuckDB, CSV, PDF or any supported
  document into the pipeline to refresh the vector store (versioned snapshots,
  ingest runs, replace vs. append tracked).
- Multi-format extraction stage reusing `arancel-mx` parsers.
- Cleaning module **between parser and normalizer**.
- Normalization, validation and reconciliation stages preserved as explicit,
  testable pipeline stages.
- Ingestion of the `arancel-mx` DuckDB snapshot into the RAG corpus.
- Multi-strategy chunking with **hierarchical-structural** as the principal
  strategy and full citation metadata.
- Embeddings (1536-dim, `text-embedding-3-small`) + pgvector with **HNSW as the
  default index** and cosine distance ops.
- Hybrid retrieval, reranking, confidence, citations, abstention.
- **Pydantic schemas for all I/O + guardrails** (input, retrieval, output).
- **Golden set + code evals** for retrieval and generation quality.
- Streamlit UI.
- Dockerised deployment.
- Observability: agent trace logs, error tracking, structured logging.

### Out of scope (for now)
- Changing the upstream `arancel-mx` product or republishing its releases.
- Legal advice or automatic binding classification; the LLM is never the decider.
- Authentication/multi-tenancy (single-user local for now; review later).
- Real-time fetching of DOF changes (refresh is an explicit upload/ingest step).

## 4. Architecture

### 4.0 Architecture style

**Modular monolith at the system level; hexagonal (ports & adapters) applied
selectively inside the AI-facing modules.**

- **System level — modular monolith.** One FastAPI process, split into
  modules that own their data and talk through explicit contracts with
  one-way dependencies. One deploy, one database, no network hops between
  modules. This is the legacy RAG project's shape, made explicit as modules.
- **Inside AI-facing modules — hexagonal.** These are the edges that actually
  change: LLM provider, embedding model, reranker, vector store, file formats,
  tracing vendor. Each such module has a pure core, `ports.py` (Protocols) and
  `adapters/` (concrete implementations), wired in one composition root.
- **Selective means selective.** Modules with no volatile edge (config, thin
  CRUD, API translation) stay plain layered code; adding ports where there is
  nothing to swap is ceremony, not architecture.

#### Modules

| Module | Owns | Depends on |
| --- | --- | --- |
| `corpus` | Ingestion pipeline: extract → clean → normalize → validate → reconcile → chunk → embed → index; `documents`, `chunks`, `ingest_runs`, `dataset_snapshots` | shared |
| `retrieval` | Query embed, hybrid search (vector HNSW + lexical), RRF fusion, rerank; retrieval schemas | `corpus` ports (chunk store, embedder) |
| `classification` | Grounded generation, confidence rubric, citations, abstention, guardrails | `retrieval` port, LLM port |
| `observability` | Structured events, trace sink, error capture; `trace_events` | shared |
| `shared` | Pydantic base contracts, `Settings`, DB session, dependency factories, domain exceptions | — |
| `api` | HTTP routers: parse, inject, map exceptions to status codes | all modules |
| `ui` | Streamlit client (separate process, HTTP only) | `api` over HTTP |
| `evals` | Golden set, metrics, harnesses | modules via public contracts |
| `prompts` | **All LLM/agent prompt templates** (Jinja2, versioned, one file per role). Not code; a shared asset folder owned by no module. | — (read by `shared.prompt_loader`) |

#### Prompts module (decision 2026-12-23)

Prompts are **not** scattered as f-strings, constants or prompt text inside
services. They live in one top-level folder, one file per prompt role, so a
prompt edit is a **single-file change**:

```text
prompts/
  classification/
    v1/
      system.j2          # role + rules + output schema for the classifier
      user.j2            # the question + retrieved evidence
  query_reformulation/
    v1/
      system.j2
      user.j2
  structured_extraction/
    v1/
      system.j2
      user.j2
  guardrails/
    v1/
      input_check.j2
      output_check.j2
  ...
```

- Layout: `prompts/<use_case>/<version>/<role>.j2` — the same convention the
  legacy project used (`app/prompts/<use_case>/<version>/<role>.j2`), moved to
  a top-level `prompts/` folder.
- **One file per role** (`system.j2`, `user.j2`, `examples.j2` kept separate,
  `input_check.j2`, ...). Editing a prompt touches exactly one `.j2` file.
- **Versioned**: `prompts/<use_case>/v1/`; a behavioural change is a new
  `v2/` directory, the call site passes `version="v2"`, and the version is
  echoed in the response (`prompt_version`). No silent edits to a shipped
  version.
- Rendered by `shared/prompt_loader.py` (Jinja2, `StrictUndefined`, no
  f-string prompt building in Python; a typo in a variable fails at render
  time). Templates are loaded lazily — no import-time file read.
- Optional: `prompts/README.md` indexes every use case, version, owning module
  and expected variables.

#### Dependency rules

- `api` → modules; `classification` → `retrieval` → `corpus`; `observability`
  is used by all. **No edge points backwards** (corpus never imports retrieval or
  classification).
- A module imports another module only through its public contract
  (`schemas.py` / `ports.py`), never its internals (`adapters/`, `models.py`,
  `repository.py`).
- A module owns its tables; nobody else writes them. Cross-module reads go
  through the owning module's port.
- The former layer rules still hold inside a module: router = HTTP only, service
  = side effects, core = pure logic, repository = SQL. A service never raises
  `HTTPException`; services raise domain exceptions mapped in the router.
- Contracts are Pydantic models or `Protocol`s. Tests swap collaborators through
  `dependency_overrides` on `lru_cache`d, lazy factories in one composition
  root.

#### Ports and adapters (the volatile edges)

| Port (core-owned Protocol) | Adapter(s) |
| --- | --- |
| `Extractor` (per format) | arancel-mx parsers (copied), PDF/HTML/DOCX/CSV/JSON/TXT extractors, DuckDB reader |
| `Embedder` | OpenAI `text-embedding-3-small` (1536) |
| `LLMClient` | DeepSeek flash primary, gpt-6-luna fallback (LiteLLM); native structured output (`response_format: json_schema`); `instructor` optional, added only if validation retries become painful |
| `Reranker` | cross-encoder multilingual (lazy import; fake in tests) |
| `ChunkStore` | Postgres + pgvector (HNSW, cosine) |
| `TraceSink` | Postgres `trace_events` + Logfire |
| `SnapshotReader` (per format) | read-only DuckDB, CSV, PDF/HTML/DOCX/JSON/TXT, uploaded file |
| `PromptLoader` | `prompts/<use_case>/<version>/<role>.j2` via Jinja2 (`StrictUndefined`) |

#### Why not the alternatives

- **Full hexagonal everywhere** — a port per class for config, routers and
  schemas buys indirection with no swap point; rejected.
- **Microservices** — one user, one process, one database, low traffic; network
  partitions and operational cost with no scaling need; rejected until a
  measured bottleneck says otherwise (e.g. CPU-bound ingestion worker).
- **Vertical slices** — good for feature velocity, but the pipeline and
  retrieval share contracts (chunk, citation, confidence) that would be
  duplicated; modules keep the shared contracts in one owner.
- **Layered monolith with package-level separation only** (the legacy shape) —
  works, but the borders were implicit; with 8 modules and 7 ports we make the
  borders explicit and test them (import-direction tests in maintainability
  suite).

#### Structural invariants to enforce with tests

- Import-direction test: no module imports another's internals; no backwards
  edges.
- No import-time I/O or network; heavy libraries (torch, cross-encoder, parsing
  libs) imported lazily inside adapters.
- Every port has at least one real adapter and one fake; the default suite uses
  fakes only.
- Two declarative bases deliberately: portable tables on one `Base`,
  Postgres-only `Vector`/`JSONB` tables on `RagBase` (SQLite tests stay
  compilable).
- Streamlit is an HTTP-only client: no DB access, no migrations, the only
  published port. API is internal to the compose network.

```
streamlit (HTTP only, only published port)
        |
        v
api (FastAPI) — routers + composition root
   |
   +--> corpus        extract --> clean --> normalize --> validate --> reconcile --> chunk --> embed --> index
   |        (ports: Extractor, Embedder, ChunkStore)
   +--> retrieval     query embed + HNSW vector + lexical -> RRF -> rerank
   |        (ports: Embedder, ChunkStore, Reranker)
   +--> classification grounded answer + citations + confidence + abstain + guardrails
   |        (ports: Retrieval, LLMClient)
   +--> observability  structlog + trace sink (Postgres + Logfire) + error capture
   v
postgres + pgvector (documents, chunks, ingest_runs, dataset_snapshots, trace_events)
   ^
duckdb / csv / pdf / ... snapshot (read-only, pinned dataset_version)
```

### 4.1 Extraction (multi-format)
- Formats: **XLSX, PDF, HTML, DOCX, CSV, JSON, TXT** (confirmed set), plus
  DuckDB read-only as an ingestion source.
- An `Extractor` protocol + registry keyed by format, mirroring the old `Parser`
  protocol/registry.
- Customs-specific parsers ported from `arancel-mx` behind the protocol;
  generic formats get structural extractors that retain page/section markers.
- Output: typed `ExtractedRecord` / plain row dicts with source identity
  (document id, URL, SHA-256, page/sheet/row).

### 4.2 Cleaning (between parser and normalizer)
- Explicit `Cleaning` module, separate from normalization:
  - null placeholders, whitespace/encoding normalization, currency/units
    quoting, duplicate removal by content hash, boilerplate stripping,
    safe truncation for embeddings.
  - routing policy `valid` / `quarantined` / `discarded` with a JSON report on
    the ingest run.
- Cleaning never invents values and never applies legal logic; normalization
  owns canonical code/rate format; validation owns acceptance.

### 4.3 Normalization / validation / reconciliation (from arancel-mx)
Preserve as separate stages with the upstream contracts: normalize codes and
duties → validate hierarchy integrity, dates, parent existence, rate kinds →
reconcile field-level and NICO inheritance → record version and provenance.
For raw source documents these transform; for the consolidated DuckDB snapshot
they run in **verify mode** (assert and report rather than rewrite).

### 4.4 Chunking strategy catalogue
`Chunker` ABC + registry, plus comparison strategies from the prior repo
(fixed_size, recursive, semantic, sentence_window, hierarchical text,
contextual_retrieval, propositional).

**Principal: `hierarchical_structural`** — chunk per hierarchy node path
(`hs2 → hs4 → hs6 → fraccion8 → nico10`) from the DuckDB, embedding the full
path context plus node description and unit. **Rates are not embedded** (see
below).

Chunk metadata contract (mandatory for citations):
`chunk_id`, `document_id`, `strategy`, `level`, `code`, `parent_path`,
`description`, `igi_text/kind/value`, `ige_*`, `unit_code/name`,
`ligie_version`, `dataset_version`, `record_id`, `record_hash`,
`source_document_id`, `source_url`, `source_sha256`, `page`/`section`,
`effective_from/to`, `validity_basis`, `chunk_hash`. Stored in JSONB `metadata`.

**Granularity decision (2026-12-23)**: **all levels** (`hs2`..`nico10`), one
chunk per hierarchy node with its ancestor path. Rationale: 11,393 of 26,648
rows have descriptions under 25 characters, so coarse levels carry the
discriminative text; customs reasoning walks the tree.

**Rates placement decision (2026-12-23 — option B):** rates live in **metadata
only**, never in the embedded text. Retrieval ranks on product semantics; the
current rate is resolved from the record at answer time with its validity dates
(`rate_effective_from/to`). Rate-specific questions ("qué fracciones están
exentas") go through a **structured rate/validity filter path** (JSONB filter),
not semantic search — this path must be specified in the retrieval spec.

### 4.5 Storage (Postgres + pgvector)
- `documents` (1) — `chunks` (N, ON DELETE CASCADE).
- `chunks.embedding vector(1536)` nullable; `metadata jsonb` GIN; `content_tsv`
  FTS + GIN.
- **HNSW** default index: `vector_cosine_ops`, `m=16`, `ef_construction=128`,
  `ef_search` per query; operator `<=>`.
- Additional tables: `ingest_runs`, `dataset_snapshots` (version pin + SHA-256),
  `trace_events` (if persisted locally).
- Alembic migrations; startup guard fails if extension/index missing.

### 4.6 Retrieval and generation
- Hybrid retrieval: HNSW vector + lexical FTS (Spanish) → RRF (k=60) →
  cross-encoder rerank (multilingual).
- **Structured rate/validity filter path**: queries about rates (exento, 5%,
  prohibida, vigencia) filter `metadata` JSONB directly instead of relying on
  semantic similarity.
- Query reformulator for colloquial product descriptions → customs terminology
  (logged; never changes the answer's citations).
  - **Legacy baseline** (`master_ai_engineering_lidr/app/generation/rag/query_reformulator.py`):
    one LLM call distils the input into a structured `EstimationQuery`
    (`summary`, `search_query`, optional `sector`, `technologies`, `project_year`,
    `confidence`, `source`), translating Spanish transcript → English corpus
    vocabulary. Advisory only: on failure it degrades to a truncated-text query
    marked `source="fallback"` with capped confidence, and never raises except
    on empty input. Its optional fields double as **structured extraction** used
    as retrieval **filters** (a guess is worse than `None`).
  - **Planned v1 query-processing pipeline** (the reformulation spec owns the exact
    steps and thresholds):
    1. **Normalize** — invisible chars, whitespace, length caps; detect language
       (ES/EN); detect rate-question intent (exento / % / prohibida / vigencia)
       which routes to the structured JSONB filter path.
    1a. **Input minimum (decision 2026-12-23)** — after normalization, a query
       shorter than **15 characters** is rejected before any LLM call: HTTP 422
       with a typed error (`query_too_short`, `min_chars: 15`), and the UI shows
       a message that the request has not enough characters. The 15-char check
       counts visible characters after stripping invisible/zero-width and
       collapsing whitespace. The same rule is enforced in the Pydantic schema
       (`min_length=15`) so API and UI cannot disagree.
    2. **Structured extraction (evidence-bounded) — CONFIRMED for v1
       (decision 2026-12-23)**: a typed Pydantic `ClassificationQuery`:
       `product_terms[]`, `material`, `use`, `presentation`, `brand_or_model`,
       `origin_country`, `destination_regime` (import/export/temporary),
       `hinted_codes[]`, `rate_question` (bool), `missing_facets[]` (what the
       user did not state — drives the reformulation confidence and the
       abstention `missing_evidence`). Values come only from the input; nothing
       is invented. This is how vague inputs are made precise: the extractor
       names the facets that are missing instead of guessing them.
    3. **Query rewriting** — produce `search_query` (customs terminology, Spanish
       corpus, no operators), a **legacy/description variant** and a **heading-level
       variant**, plus optional **multi-query variants** (1–3, cheap model) for
       ambiguous products; all variants go through retrieval and RRF.
    4. **No HyDE / no invented code**: the model may not generate a tariff code as
       a retrieval document; `hinted_codes[]` from the user (e.g. "0402.10.01")
       are validated against the snapshot and used as exact-match filters, not as
       semantic queries.
    5. **Fallback** — on LLM failure the cleaned text is used as `search_query`
       with `source="fallback"` and capped confidence (legacy pattern).
  - Every reformulation is logged in the trace (model, prompt version, variants,
    entities) and the UI shows what was reformulated (diagnostics tab).
- **LLM**: DeepSeek flash primary, **gpt-6-luna** fallback (pricing given by
  the user: $0.10 / M input, $0.50 / M output, $0.01 / M cached input).
- Grounded structured output (Pydantic): `result`, `candidate_codes[]`,
  `justification` per step with evidence, `citations[]`, `confidence`,
  `abstained`, `missing_evidence[]`.
- **Confidence**: deterministic rubric (retrieval similarity, rerank score,
  candidate agreement, evidence coverage); LLM self-report advisory only;
  configurable threshold with explicit abstention.
- **Guardrails**: input guard (scope, injection, length — **min 15 visible
  characters**, `min_length=15` in the schema, 422 `query_too_short` with the
  UI message; max input cap from settings), retrieval guard (minimum evidence),
  output guard (schema validation, citation coverage, unsupported-claim
  stripping), adversarial/off-topic refusal.
- Explicit disclaimer; human review is the decision point.

### 4.7 Streamlit UI
- Tabs: Ask (classification), Evidence/citations viewer, Ingest/upload +
  status, Retrieval diagnostics, Config/health.
- HTTP client only; only Streamlit publishes a host port.
- Answer card: result, confidence, citations, "why" chain, abstention reason.
- **Short-query error state**: when the input is under 15 visible characters the
  UI blocks the request before calling the API and shows an inline error (`La
  consulta debe tener al menos 15 caracteres`); the API enforces the same rule
  and returns 422 `query_too_short`, which the UI renders with the retry
  guidance.

### 4.8 Observability
- **Structured logging**: structlog JSON, per-stage events with run id,
  latency, counts; never log secrets/PII.
- **Agent trace logs**: per-request trace (reformulate, retrieve, rerank,
  generate, guard), tool calls, model, tokens, cost, latency; **persisted in
  Postgres `trace_events` AND exported to Logfire**.
- **Vendors**: same as the legacy RAG project — **structlog + Pydantic Logfire**
  (no Sentry, no Langfuse, no OpenTelemetry, no Prometheus were present there).
- **Error tracking**: legacy had no dedicated tracker; errors are captured as
  structured `error` events, Logfire exception spans and `trace_events` rows
  (request id, stage, error type, message). No new vendor.
- **Metrics**: latency, retrieval hit rate, abstention rate, citation coverage.

### 4.9 Docker
- `docker compose`: `postgres (pgvector/pgvector:pg16)`, `redis`
  (`redis/redis-stack:7.4.0-v0`, RediSearch for the semantic cache), `api`,
  `streamlit`.
- One image, one build; api internal; streamlit only published port;
  entrypoint runs migrations; healthchecks; read-only snapshot mount.
- Ingestion accepts uploads / a mounted snapshot directory.
- **First start**: the ingestion pipeline runs automatically the first time the
  stack is turned on (in-process background task), and can be re-activated
  from the UI or API.

### 4.10 Ingestion update path
- API + UI to submit a new DuckDB, CSV, PDF or supported document.
- Each submission creates an `ingest_run` with a pinned `dataset_snapshot`
  (SHA-256, dataset_version when present).
- Modes: **replace snapshot** (new dataset version → re-chunk/re-embed) vs
  **append documents** (new PDFs/notes) — explicit per submission.
- Pipeline stages emit a per-run report (extract/clean/normalize/validate/
  reconcile counts, quarantined/discarded rows).
- **First start**: an in-process background task runs the pipeline automatically
  when the stack is turned on; same entry point re-callable from UI/API.

### 4.11 Planned final answer contract (subject to the M1 spec)

The response of `POST /v1/classify` is a Pydantic model with this shape. Dummy
values mirror the real snapshot (`0402.10.01`, NOM-222, chapter 04 note).

```json
{
  "request_id": "req_01JQ8Z4K9M2T",
  "trace_id": "tr_01JQ8Z4K9M2T",
  "status": "answered",
  "abstained": false,
  "query": {
    "text": "leche en polvo descremada para importar a México",
    "normalized_terms": ["leche en polvo", "descremada"],
    "reformulated": "Leche en polvo o en pastillas, descremada, fracción 0402.10",
    "reformulation_model": "deepseek-flash",
    "variants": [
      "leche en polvo descremada",
      "leche en polvo o en pastillas"
    ],
    "extracted": {
      "product_terms": ["leche en polvo", "descremada"],
      "material": null,
      "use": null,
      "presentation": "polvo",
      "brand_or_model": null,
      "origin_country": null,
      "destination_regime": "import",
      "hinted_codes": [],
      "rate_question": false,
      "missing_facets": ["material", "use", "origin_country"]
    },
    "source": "llm",
    "confidence": 0.8
  },
  "result": {
    "code": "04021001",
    "formatted_code": "0402.10.01",
    "level": "fraccion8",
    "description": "Leche en polvo o en pastillas.",
    "name": "Leche en polvo o en pastillas.",
    "path": [
      {"level": "hs2", "code": "04", "description": "Leche y productos lácteos; huevos de ave; miel natural; productos comestibles de origen animal, no expresados ni comprendidos en otra parte."},
      {"level": "hs4", "code": "0402", "description": "Leche y nata (crema), concentradas o con adición de azúcar u otro edulcorante."},
      {"level": "hs6", "code": "040210", "description": "En polvo, gránulos o demás formas sólidas, con un contenido de materias grasas inferior o igual al 1.5 % en peso."},
      {"level": "fraccion8", "code": "04021001", "description": "Leche en polvo o en pastillas."}
    ],
    "rates": {
      "igi": {"text": "45", "kind": "ad_valorem", "value": 45.0},
      "ige": {"text": "Ex.", "kind": "exento", "value": 0.0},
      "unit": "Kg",
      "rate_effective_from": "2022-12-12",
      "rate_effective_to": null,
      "validity_basis": "legal"
    },
    "dataset_version": "2026.12.23.r0001",
    "ligie_version": "LIGIE-2022"
  },
  "candidates": [
    {"rank": 1, "code": "04021001", "formatted_code": "0402.10.01", "score": 0.91, "rerank_score": 0.87, "reason": "Coincide el producto y la presentación (polvo)."},
    {"rank": 2, "code": "04021099", "formatted_code": "0402.10.99", "score": 0.62, "rerank_score": 0.41, "reason": "Residual del mismo subencabezado."}
  ],
  "justification": {
    "summary": "La mercancía es leche en polvo con menos de 1.5 % de materia grasa; la fracción 0402.10.01 es la específica y prevalece sobre la residual.",
    "steps": [
      {"step": 1, "claim": "Se clasifica en el Capítulo 04 por ser producto lácteo.", "evidence_chunk_ids": ["chunk_04_note_1"], "citation_ids": ["cit_01"], "rule_id": "GIR-1"},
      {"step": 2, "claim": "La partida 0402 cubre leche en polvo.", "evidence_chunk_ids": ["chunk_0402"], "citation_ids": ["cit_02"], "rule_id": "GIR-1"},
      {"step": 3, "claim": "La fracción específica es 0402.10.01 y no la residual 0402.10.99.", "evidence_chunk_ids": ["chunk_04021001"], "citation_ids": ["cit_03"], "rule_id": "GIR-6"}
    ]
  },
  "citations": [
    {"citation_id": "cit_01", "chunk_id": "chunk_04_note_1", "kind": "national_note", "label": "Nota nacional capítulo 04, nota 1", "code": null, "level": null,
     "record_id": null, "record_hash": null, "dataset_version": "2026.12.23.r0001",
     "source_document_id": "source-20e156bd...", "source_authority": "Secretaría de Economía / SHCP",
     "source_title": "Notas nacionales LIGIE (DOF)", "source_url": "https://dof.gob.mx/...", "source_sha256": "37d58ab9...",
     "page": 12, "section": "04"},
    {"citation_id": "cit_02", "chunk_id": "chunk_0402", "kind": "tariff_node", "label": "Partida 04.02", "code": "0402", "level": "hs4",
     "record_id": "20b83456...", "record_hash": "95a1d9c5...", "dataset_version": "2026.12.23.r0001",
     "source_document_id": "source-ab25ab82...", "source_authority": "Cámara de Diputados",
     "source_title": "Texto vigente LIGIE 2022", "source_url": "https://www.diputados.gob.mx/LeyesBiblio/pdf/LIGIE_2022.pdf", "source_sha256": "...",
     "page": 220, "section": null},
    {"citation_id": "cit_03", "chunk_id": "chunk_04021001", "kind": "tariff_node", "label": "Fracción 0402.10.01", "code": "04021001", "level": "fraccion8",
     "record_id": "5714cf6c...", "record_hash": "01e9486a...", "dataset_version": "2026.12.23.r0001",
     "source_document_id": "source-cb3d8f4d...", "source_authority": "Secretaría de Economía / SNICE",
     "source_title": "FRACCIONESARANCELARIAS-LIGIE_20261014.xlsx", "source_url": "https://www.snice.gob.mx/...", "source_sha256": "...",
     "page": null, "section": null},
    {"citation_id": "cit_04", "chunk_id": "chunk_nom_04021001_1", "kind": "nom_requirement", "label": "NOM-222-SCFI/SAGARPA-2018 (numeral 1)", "code": "04021001", "level": "fraccion8",
     "record_id": null, "record_hash": null, "dataset_version": "2026.12.23.r0001",
     "source_document_id": "source-63d4fda8...", "source_authority": "Secretaría de Economía",
     "source_title": "ACUERDO-REGLAS-SE-02ABRIL2026-BIBLIOTECA_20260520-20260520.pdf", "source_url": "https://www.snice.gob.mx/...", "source_sha256": "95952c44...",
     "page": 481, "section": null},
    {"citation_id": "cit_05", "chunk_id": "chunk_gir_1", "kind": "gir_rule", "label": "Regla General Interpretativa 1", "code": null, "level": null,
     "record_id": null, "record_hash": null, "dataset_version": "2026.12.23.r0001",
     "source_document_id": "source-ligie-consolidated", "source_authority": "Cámara de Diputados",
     "source_title": "LIGIE texto vigente (consolidado)", "source_url": "https://www.diputados.gob.mx/...", "source_sha256": "...",
     "page": 848, "section": "GIR"},
    {"citation_id": "cit_06", "chunk_id": "chunk_gir_6", "kind": "gir_rule", "label": "Regla General Interpretativa 6", "code": null, "level": null,
     "record_id": null, "record_hash": null, "dataset_version": "2026.12.23.r0001",
     "source_document_id": "source-ligie-consolidated", "source_authority": "Cámara de Diputados",
     "source_title": "LIGIE texto vigente (consolidado)", "source_url": "https://www.diputados.gob.mx/...", "source_sha256": "...",
     "page": 849, "section": "GIR"}
  ],
  "confidence": {
    "score": 0.84,
    "band": "high",
    "threshold": 0.70,
    "components": {
      "retrieval_similarity": 0.88,
      "rerank_score": 0.87,
      "candidate_agreement": 0.75,
      "evidence_coverage": 1.0
    },
    "rationale": "Retrieval fuerte y evidencia completa para la fracción específica; acuerdo moderado entre candidatos."
  },
  "missing_evidence": [],
  "related_requirements": {
    "noms": [
      {"nom": "NOM-222-SCFI/SAGARPA-2018", "numeral": 1, "numeral_meaning": "import_noms", "scope": "Únicamente: Leche en polvo o deshidratada descremada.", "annex_page": 481, "citation_id": "cit_04"}
    ],
    "national_notes": [
      {"chapter": "04", "note_number": "1", "citation_id": "cit_01"}
    ],
    "gir_rules": [
      {"rule_id": "GIR-1", "label": "Regla General Interpretativa 1", "citation_id": "cit_05"},
      {"rule_id": "GIR-6", "label": "Regla General Interpretativa 6", "citation_id": "cit_06"}
    ]
  },
  "guardrails": {
    "input": "pass",
    "retrieval": "pass",
    "output": "pass",
    "citation_coverage": 1.0,
    "unsupported_claims_removed": 0
  },
  "review": {
    "required": true,
    "state": "pending",
    "endpoint": "POST /v1/reviews/req_01JQ8Z4K9M2T",
    "disclaimer": "Sugerencia de apoyo a la revisión humana. No constituye una determinación legal ni una clasificación arancelaria vinculante."
  },
  "generation": {
    "model": "deepseek-flash",
    "fallback_used": false,
    "prompt_version": "classify-v1",
    "tokens_in": 4210,
    "tokens_out": 512,
    "cost_usd": 0.0009,
    "cache_hit": "miss"
  },
  "trace": {
    "latency_ms": 1840,
    "stages_ms": {"reformulate": 310, "retrieve": 120, "rerank": 240, "generate": 1050, "guard": 120},
    "retrieved_chunk_ids": ["chunk_04_note_1", "chunk_0402", "chunk_04021001", "chunk_04021099"]
  }
}
```

**Abstention variant** (`status: "abstained"`, `abstained: true`): `result` is
`null`, `candidates` holds whatever retrieval found ranked by score,
`confidence.band` is `"insufficient"` and `missing_evidence` lists what was
needed, e.g.:

```json
{
  "status": "abstained",
  "abstained": true,
  "result": null,
  "confidence": {"band": "insufficient"},
  "missing_evidence": [
    {"kind": "rule", "detail": "No hay GIR aplicable indexada para la Sección VII.", "needed_to_decide": true},
    {"kind": "description", "detail": "La descripción del producto no especifica material ni uso.", "needed_to_decide": true}
  ]
}
```

**Unknown-code variant**: empty retrieval → `status: "no_evidence"`,
`abstained: true`, `candidates: []`, `missing_evidence` explains that the
corpus has no match and gives retry guidance.

### 4.12 Review record (persisted)

`review_decisions` row: `request_id`, `reviewer`, `decision`
(`accepted|rejected|modified`), `final_code`, `comment`, `reviewed_at`; feeds
the golden set.

### 4.13 Cross-cutting practices carried from the legacy project

Verified in `../master_ai_engineering_lidr` (`rules/*.md`, `app/health.py`,
`app/dependencies.py`, `app/middleware/`, `app/guardrails/`, `evals/`,
`scripts/`, `tests/test_docs_links.py`, `tests/test_docker_setup.py`,
`.github/workflows/ci.yml`). These become `rules/development.md`, `rules/api.md`,
`rules/security.md`, `rules/qa.md`, `rules/closeout.md` when M1 lands.

**Seams and wiring**
- **Dependency factories**: every shared singleton (`Settings`, DB session,
  `LLMClient`, `Embedder`, `ChunkStore`, `Reranker`, caches, prompt loader) is a
  `lru_cache`d, lazy, side-effect-free factory in one composition root; never
  constructed in a route body; replaced in tests via `app.dependency_overrides`.
- **No import-time I/O or network**: modules import cleanly with no `.env`, no
  DB, no model download; heavy libs (torch, cross-encoder, pymupdf, python-docx)
  imported lazily inside adapters. A maintainability test asserts this.
- **Exceptions**: services raise domain exceptions (`QueryTooShortError`,
  `EmbedderError`, `LLMUnavailableError`, …); routers translate them to status
  codes. A service never raises `HTTPException`; a response never carries a stack
  trace, provider body or secret — fixed user message + logged cause.
- **`response_model` law**: every route declares `response_model` naming the
  type it returns; never the request model. Request/response schemas are
  `extra="forbid"` where the contract says so.

**Health and readiness**
- Two probes, like legacy `app/health.py`: `GET /health` = **liveness**, touches
  nothing (no DB, no Redis, above all no LLM); `GET /health/ready` =
  **readiness**, checks DB + Redis with a 2 s timeout and returns **503** when one
  is down; also never calls an LLM.
- Compose healthchecks per service (not a Dockerfile `HEALTHCHECK`, because one
  image serves API and Streamlit). Entrypoint runs `alembic upgrade head` then
  `exec "$@"`; `RUN_MIGRATIONS=false` for the Streamlit container.

**Cost, idempotency, runtime toggles**
- **Usage ledger**: per-request tokens in/out, cache hit, model, cost USD
  (prices in settings, rounded), plus a running total endpoint; same pattern as
  legacy `UsageLedger`.
- **Idempotency**: `POST /v1/classify` accepts an optional `idempotency_key`;
  store key = `sha256(key + "\x00" + normalized_query)`, bounded FIFO (256),
  so a retry does not pay twice. Redis-backed now that Redis exists, in-process
  fallback.
- **Runtime toggles**: retrieval/quality switches (e.g. `rerank_enabled`,
  `abstention_threshold`, `hallucination_gate_enabled`) read from a Redis hash
  with `Settings` as the default and fallback; bounds validated at the route
  (422); a maintainability test pins each toggle to a `Settings` field.
- **Caching**: exact-match + semantic cache (bucket key includes
  `prompt_version` so different prompts never share an entry; cosine threshold
  default 0.92; `log_only` mode for calibration); Redis unreachable → proceed
  uncached with a warning, never an error. Provider prompt caching is the second
  layer.
- **Retries**: only on rate limits, bounded backoff (1 s, 2 s, 4 s, as the
  legacy embedder); timeouts configured on every provider call; caps on output
  tokens. Never retry a validation error or a 4xx.

**Security guardrails (legacy `rules/security.md`)**
- **Input guardrail** before any LLM call: length (min 15 visible chars,
  max from settings), prompt-injection patterns, PII, and **moderation as an
  optional layer behind a settings flag** (`MODERATION_ENABLED`, off by
  default; on only when the API key is present); raises
  `InputGuardrailViolation` — never fix-and-retry.
- **CORS**: not configured (decision 2026-12-23). The UI calls the API
  server-side (Streamlit is a Python HTTP client, not a browser), so no browser
  origin exists. Add a CORS middleware only if a browser client appears.
- **Output guardrail**: schema re-validation, citation coverage, scope filter
  (refuse off-topic), strip unsupported claims.
- **Never logged**: API keys/tokens/headers, rendered prompts or template text,
  request/response payload text, full provider exception bodies (log type +
  message truncated to ≤400 chars). Log shapes and counts instead: `chars`,
  `chunk_count`, `prompt_version`, `model`, tokens, latency, `cache_hit`.
- **Input caps table** in the security rule: every free-text input has an explicit
  maximum in the schema; every upload path has an extension allow-list and a
  size cap; never rely on the client.
- **Secrets**: only `.env` (gitignored, `.dockerignore`d, `.env.example` has
  names + empty placeholders) and `Settings`; no `os.getenv` in new code; tests
  use fake keys. Optional `X-Service-Token` middleware that is disabled when the
  token is unset (cheap, matches legacy; not auth, just a door).

**Contract, docs and CI gates**
- **Route contract check**: `docs/contract/streamlit-consumed-routes.json` +
  `scripts/check_contract.py` — every route the UI calls exists in the OpenAPI
  schema with the right verb; a CI job, no server, no network.
- **Docs link/structure test**: `tests/test_docs_links.py` — Markdown links and
  backticked repo paths resolve, folder indexes link every file, every spec is
  in `docs/decisions.md`.
- **Container boundary pinned as data**: `tests/test_docker_setup.py` reads
  compose/Dockerfile as YAML/text and asserts the invariants (only Streamlit
  publishes a port, one image, probes per service, entrypoint runs migrations).
- **`.dockerignore`**: `.env`, `.venv/`, `.git/`, `.codewhale/`, caches, `var/`,
  `tests/`, `docs/`, `specs/`, `rules/`, `evals/`; one `build:` on one service,
  BuildKit cache mount for `uv`, image not bloated with the uv cache.
- **CI**: lint (ruff) → hermetic suite (dummy keys, never a real model in CI) →
  route contract → smoke (mocked LLM, compose) → UI (Playwright) → docs check;
  heavier jobs (mutation, performance, live LLM, evals) scheduled or manual.
  `concurrency: cancel-in-progress`; `permissions: contents: read`.

**Evals and smoke**
- **Golden dataset CLI** (`evals/run.py`): in-process `TestClient` by default,
  `--http` to hit a real server, `--limit`, `--output report.json` for diffing;
  metrics: schema adherence, cost bounds, content recall (plus our recall@k,
  MRR, top-1/top-3, abstention precision, citation coverage).
- **Post-deploy smoke script** (`scripts/smoke_test.py`, stdlib only, no LLM by
  default): UI answers on its public URL, UI health probe green, API NOT reachable
  from the host, API reachable inside the network, a guarded route rejects an
  unauthenticated call; `--with-llm` opts into one real call.
- **Startup validation**: config/snapshot checks fail closed in production (raise)
  and log a warning in development.
- **Correlation**: one `request_id` and `trace_id` per request, echoed in the
  response and attached to every structured log event and trace row.

**Testing hygiene (from `rules/testing.md` of legacy)**
- Hermetic by default: no `.env`, no DB, no Redis, no provider key; fake LLM
  answers structured calls by `response_model`; `postgres` marker opt-in;
  destructive fixtures delete only rows the test wrote (marker/prefix);
  never import torch in a hermetic test; pure functions get pure tests;
  mutation scoped to decision logic, run in Linux container, report mapped score
  and unmapped count separately; report the baseline pass count and never let
  the suite shrink unexplained.

**Gotchas list (numbered, append-only — adopt from legacy `AGENTS.md`)**
- When the project has code, `AGENTS.md` carries a numbered **“gotchas that
  have already bitten”** list, like the legacy project did (it reached 117).
  One entry per trap that cost real time: a one-line symptom, the cause, the
  rule that prevents it, and the file that enforces it.
- Append-only: entries are never renumbered or deleted; a fixed trap is marked
  with the commit/spec that fixed it. Rule of thumb: if it can bite twice, it
  becomes a gotcha.
- The first entries are already known from planning and seed the list: one
  image serves API and Streamlit so healthchecks live per service in compose,
  not in the Dockerfile; `.gitignore` does not untrack, so `.codewhale/` needed
  `git rm --cached`; 11,393 descriptions are under 25 chars so leaf-only
  chunking would under-retrieve; rates live in metadata so a rate change never
  needs re-embedding; mutate defaults must never reach a real model.

## 5. Source migration (arancel-mx → this repo)

Per Q2, ingestion must accept new files, so the `arancel-mx` extraction,
normalization and reconciliation code becomes part of this repo's pipeline.
**Mechanism decision (2026-12-23): copy the code into this repo and modify it as
needed — do NOT add `arancel-mx` as a dependency.** Record attribution and every
deviation from upstream. Inventory: `parsers/{workbooks,profiles,nom_annex,decrees,documents,legal_operations,legal_tariff_operations}.py`,
`domain/normalization.py`, `pipeline/hierarchy.py`, reconciliation modules,
plus the DuckDB schema constants as read-only contract.

## 6. Milestones

M0 Plan approved; `docs/` + `rules/` populated from the review; `specs/` scaffold.
M1 Repo skeleton, config, docker compose, health, Alembic baseline, CI
   (lint, hermetic suite, docs check).
M2 Extraction + cleaning + normalization/validation/reconciliation with tests.
M3 DuckDB/CSV/PDF/... ingestion path + snapshot pinning + run reports.
M4 Hierarchical-structural chunker + metadata contract + chunker tests.
M5 Embeddings + pgvector HNSW + lexical FTS + repository.
M6 Hybrid retrieval + fusion + rerank + retrieval eval.
M7 Pydantic schemas + guardrails.
M8 Grounded generation + confidence + citations + abstention.
M9 Golden set + evals (retrieval + generation, code-based metrics).
M10 Streamlit UI + Playwright Gherkin UI suite.
M11 Observability (structlog, Logfire, `trace_events`) + runbook.
M12 Docker end-to-end validation.

Testing is not a phase: every milestone ships its spec and its tests
(`rules/testing.md`, `rules/documentation.md`).

## 7. Decisions log

- **2026-12-23** — Data snapshot: `../arancel-mx/data/arancel_mx.duckdb`
  (dataset_version `2026.12.23.r0001`) is the initial source.
- **2026-12-23** — `arancel-mx/AGENTS.md` ignored as project law. Framing:
  RAG supports human review; the LLM is not the final decider/approver.
- **2026-12-23** — Ingestion must accept new DuckDB, CSV, PDF or any supported
  document to update the vector DB.
- **2026-12-23** — Embedding model: keep OpenAI `text-embedding-3-small`
  (1536 dims). Alternatives checked on Hugging Face (native dims):
  `intfloat/multilingual-e5-large` 1024, `multilingual-e5-base` 768,
  `BAAI/bge-m3` 1024, `jinaai/jina-embeddings-v3` 1024,
  `intfloat/e5-small-v2` 384 — none 1536-native, so a swap implies changing
  the column dimension. Revisit only if retrieval evals show Spanish weakness.
- **2026-12-23** — LLM: DeepSeek flash primary, gpt-6-luna fallback.
- **2026-12-23** — Formats: XLSX, PDF, HTML, DOCX, CSV, JSON, TXT.
- **2026-12-23** — Golden set + code evals + Pydantic schemas + guardrails.
- **2026-12-23** — Single-user local, auth deferred.
- **2026-12-23** — Confidence: deterministic rubric + thresholds.
- **2026-12-23** — Python 3.14.
- **2026-12-23** — Testing methodology: TDD + BDD (Gherkin `.feature`, smoke
tagged), white/gray/black box, BVA, decision tables, pairwise, state transition,
contract, integration, e2e, UI with Playwright, security and maintainability
first-class, performance, regression, mutation. LLM mocked by default; live LLM
behind a flag (`RAG_LIVE_LLM=1` / `@live_llm`). Details in `rules/testing.md`.
- **2026-12-23** — Documentation: every feature needs a spec; docs and README
updated in the same change. Details in `rules/documentation.md`, scaffold in
`specs/`.
- **2026-12-23** — Observability stack: same as legacy — structlog + Pydantic
Logfire; trace events persisted in Postgres **and** Logfire; no dedicated error
vendor (structured error events + Logfire exceptions + `trace_events`).
- **2026-12-23** — `arancel-mx` code is copied into this repo and modified as
needed, not a dependency.
- **2026-12-23** — Chunking granularity: **all levels** (`hs2`..`nico10`).
- **2026-12-23** — Classification stance approved by the user: the RAG output is
not the final decision; a human reviews and decides.
- **2026-12-23** — Rates placement in chunks: **metadata only** (option B). The
embedded text carries path + description + unit; rates are resolved from the
record at answer time with `rate_effective_from/to`, and rate questions use a
structured JSONB filter path.
- **2026-12-23** — Corpus includes national notes, NOM requirements, and the
  GIR / complementary rules (GIR extracted from
  `official-sources/ligie-consolidated.pdf`, verified around pages 848–850).
- **2026-12-23** — Redis caching enabled (exact + semantic, legacy patterns)
  with provider prompt caching as the fallback layer; Redis off the critical
  path.
- **2026-12-23** — Reviewer decisions persisted (`review_decisions`), feeding
  the golden set.
- **2026-12-23** — Query text redacted before Logfire export.
- **2026-12-23** — Spanish UI, English code and docs.
- **2026-12-23** — Ingestion runs in-process on first Docker start, re-triggerable
  from UI/API; no queue worker for v1.
- **2026-12-23** — Planned answer contract documented in §4.11 (subject to the
  M1 spec).
- **2026-12-23** — Prompts live in a dedicated top-level `prompts/` folder:
  `prompts/<use_case>/<version>/<role>.j2`, one file per prompt role, Jinja2
  with `StrictUndefined`, versioned by directory, rendered by
  `shared/prompt_loader.py`, `prompt_version` echoed in responses. No f-string
  prompts. See §4.0 "Prompts module".
- **2026-12-23** — Legacy cross-cutting practices adopted verbatim where they
  apply (§4.13): dependency factories + `dependency_overrides`, no import-time
  I/O, domain exceptions mapped in routers, `response_model` law, `/health`
  liveness + `/health/ready` readiness, per-service compose healthchecks,
  entrypoint migrations, usage ledger, idempotency key, Redis runtime toggles
  with Settings fallback, exact+semantic cache with `log_only`, bounded retry
  + timeouts, input/output guardrails, "never logged" list, input caps table,
  route contract check, docs link test, container boundary test, `.dockerignore`,
  CI job order, golden-dataset CLI runner, post-deploy smoke script, startup
  validation, request_id/trace_id correlation.
- **2026-12-23** — `instructor` stays **optional** (option b): implement the
  `LLMClient` port with native structured output (`response_format: json_schema`)
  first; add `instructor` only if validation retries become painful. LiteLLM
  remains the provider routing/fallback adapter.
- **2026-12-23** — CORS skipped for now; moderation is an optional input-guardrail
  layer behind a settings flag, off by default (option a).

## 8. Remaining open questions

No design question remains. All §9 gaps were adopted on 2026-12-23; each
becomes a spec or an explicit non-goal in the owning milestone. The plan is
approved for implementation starting at **M1 / spec 001**.

## 9. Gaps resolved before M1

All items below are **adopted decisions (2026-12-23)**. Each becomes a spec or
an explicit non-goal in the owning milestone.

### 9.1 Corpus scope (verified against the snapshot)
- **Decision 2026-12-23**: include `arancel_mx_national_notes` (266 rows) and
  `arancel_mx_nom_requirements` (3,305 rows) in the v1 corpus as additional
  documents (notes keyed by chapter/note; NOM rows keyed by fraction8), with
  citations.
- **Decision 2026-12-23**: include the **GIR** (Reglas Generales de
  Interpretación) and complementary rules in v1. They are not in the DuckDB;
  they are in `arancel-mx/data/official-sources.tar.gz` →
  `official-sources/ligie-consolidated.pdf` (894 pages; GIR + Reglas
  Complementarias around pages 848–850, `Última Reforma DOF 29-12-2025`,
  verified). v1 needs a GIR extractor over that PDF (a parser in the
  extraction stage) producing one chunk per rule with page citations.
  Decisions on section notes stay with the GIR extractor spec.
- Tables to exclude: `nico_proposal*` (proposals, not law),
  `nico_version`/amendments (historical), `weighted_tariff_indicator`
  (analytic). Corpus = `arancel_mx` view + national notes + NOM requirements
  + GIR/complementary rules + uploaded documents.

### 9.2 Licensing and attribution
- `arancel-mx` code is **Apache-2.0** (verified). Its `TERMS.md` covers the data;
  review it and ship a `NOTICE` file with the copied code attribution.
  **Decision 2026-12-23**: include `NOTICE` at M1.

### 9.3 Ingestion execution and lifecycle
- **Decision 2026-12-23**: in-process background task (no queue worker) for
  local v1. The ingestion pipeline is triggered automatically the first time
  the Docker stack is turned on, and can be re-activated manually from the UI
  or API (new snapshot / append documents).
- Idempotency: hash the uploaded artifact (SHA-256); re-uploading the same
  snapshot is a no-op with status `unchanged`. **Decision 2026-12-23**.
- Replace semantics: a new snapshot version supersedes the old one; old chunks
  are deleted after the new ones are committed (transactional swap), and the
  old snapshot row is kept for audit. Cost/time: ~26.6k chunks re-embedded per
  new version (batching 100). **Decision 2026-12-23**.
- Failure: run fails → previous active snapshot stays untouched.
- Upload limits: max file size, allowed extensions, zip-bomb guard.

### 9.4 Strategy by source type
- DuckDB snapshot → `hierarchical_structural`; uploaded PDF/DOCX/HTML/CSV/JSON/TXT
  → generic chunker (recursive/fixed) with page/section metadata. Comparison
  strategies stay internal to the chunking benchmark, not exposed in the UI.
  **Decision 2026-12-23**.

### 9.5 API surface, citations and degradation
- Endpoints (decision 2026-12-23): `POST /v1/classify`,
  `GET /v1/health`, `GET /v1/health/ready`, `POST /v1/ingest`,
  `GET /v1/ingest/{id}`, `GET /v1/chunks/{id}`, `GET /v1/trace/{id}`,
  `POST /v1/reviews/{request_id}`, plus a rate-filter query param on
  classification. Fixed by the M1 spec.
- **Answer contract**: see §4.11 for the planned final JSON schema.
- Degradation matrix: LLM primary + fallback both fail → retrieval-only
  candidates with explicit “no generated explanation” and retry guidance;
  embedder failure → 503 retry; DB down → 503; empty retrieval → abstain.
  **Decision 2026-12-23**; needs an explicit table in the API spec.

### 9.6 Evaluation methodology
- Golden set: who labels, how many cases, from where. **Decision 2026-12-23**:
  ~50 cases with a human-reviewed gold code, stored in-repo as JSON, scored with
  `recall@k`, `MRR`, top-1/top-3 code accuracy, abstention precision and
  citation coverage; thresholds fixed in the evals spec. Reuse the
  `arancel-mx` benchmark contracts (`benchmark/classification.py`).
- **Decision 2026-12-23**: the UI persists the reviewer’s decision
  (accepted/rejected, final code, comment) in a `review_decisions` table; it
  feeds the golden set.

### 9.7 Cost and caching
- Token/cost ledger per request recorded in the trace; caps on output tokens.
- **Decision 2026-12-23**: **Redis caching enabled** (exact-match + semantic
  cache, as in the legacy project: `redis/redis-stack` with RediSearch) **and
  provider prompt caching as the fallback layer**. Redis is a compose service,
  never on the critical path: unreachable → request proceeds uncached with a
  warning.

### 9.8 Security posture and Logfire export
- Single-user local: API reachable only on the compose network, no auth
  (explicit), only Streamlit publishes a port. Upload security caps as in 9.3.
- **Decision 2026-12-23**: query text is redacted before Logfire export; only
  hashes and counts leave the process.

### 9.9 Repo hygiene and UI language
- M1 also ships `LICENSE`, `NOTICE`, `.env.example`, `.gitignore`, `AGENTS.md`,
  `README.md`, `uv.lock`, `.github/workflows/ci.yml`.
- **Decision 2026-12-23**: Spanish UI (customs users); English code and docs.

### 9.10 Reranker default
- **Decision 2026-12-23**: `cross-encoder/mmarco-mMiniLMv2-L12-H384-v1` (legacy
  default), lazy-loaded, disabled by a settings flag, fake in the default suite.
