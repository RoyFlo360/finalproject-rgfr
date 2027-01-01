# AGENTS.md — Cold-start context for the next agent

**Read this first. Then read `plan.md` §4.0, §4.6, §4.7, §4.11, §4.14, §4.15, §7, §9 and
`rules/testing.md` + `rules/documentation.md`.** This file is the handoff from
the planning conversation (2026-12-23, updated 2026-12-24). It summarizes what was decided, what was
verified, and where everything lives so nothing is lost when the agent changes.

## 1. What this project is

**PACA — Product Analysis & Classification Agent** (package `customs_rag`, repo
`finalproject-rgfr`) is a **Mexican customs classification RAG** (HS / LIGIE
fracción / NICO) that
supports **human review** of tariff classification. A user describes goods in
natural language and the system returns candidate codes with the hierarchy path,
justification steps, citations to the source document, a deterministic
confidence score, and an abstention path.

- **Framing (user-approved):** the RAG output is **never** the final decision.
  A human reviews and decides. No LLM output is a legal determination.
- **Repo:** `https://github.com/RoyFlo360/finalproject-rgfr` (origin), branch
  `main`, workspace `C:\Users\dadan\OneDrive\Documentos\ai_master\final_project`.
  The `.git` was moved here from the empty clone `../finalproject-rgfr`.
- **State:** M1–M11 are implemented (specs 001–022, commits `4849da3`, `62c205b`, `045dd65`, `499dfb2`, `fd07499`, `5a97064`, `f7b0617`, `2afbbba`, `b5d5bd6`, branch `final-proj-v1`; PR #1 open against `main` with all checks green on `2afbbba`); application code exists
  under `src/customs_rag/`, the JS UI in `ui/`, evals in `evals/`, prompt
  templates in `prompts/`. The real snapshot `2026.12.23.r0001` is ingested
  into local Postgres + pgvector (30,235 chunks, all embedded; snapshot
  `snap_8a81439ca5ef`, state `active`); the 86-case golden set and migrations
  `0003_conversations` + `0004_request_log_context` exist. The no-LLM e2e passes 22/22
  (`uv run python scripts/e2e_no_llm.py`). **Docker works on this host since
  2026-12-25:** `docker compose up --build -d` has all four services healthy,
  migrations applied, the mounted snapshot auto-ingested on first start
  (30,235 chunks), `/v1/snapshot` 200, `/v1/chunks/...` 200, CORS allow-list
  and the off-topic 422 verified, web UI served on `:8501`, the `@ui` Playwright
  smoke green (`PLAYWRIGHT_UI=1 UI_BASE_URL=http://localhost:8501`). Suite: 765
  hermetic passed, 9 skipped (opt-in), 8 smoke passed.
  Spec 007 (2026-12-25): the abstained card is colored by the numeric score
  band, shows the rank-1 candidate code when `result` is null, the
  reformulation call uses `min(1024, LLM_MAX_OUTPUT_TOKENS)`, and
  `LiteLLMClient` handles the `gpt-6-luna` reasoning fallback.
  Spec 008 (2026-12-27): `LLM_MAX_OUTPUT_TOKENS` default is `3000` (the
  reformulation cap stays 1024) and the «Probar ejemplo» chips sit behind the
  Admin Panel preference «Mostrar «Probar ejemplo» en Customs Helper», off by
  default (`ui/prefs.js`, `showDemoChips`).
  Spec 009 (2026-12-27): scope-gate classifier budget is `SCOPE_GATE_MAX_TOKENS`
  (256) and `SCOPE_GATE_TIMEOUT_SECONDS` (10.0 s); the old 16-token / 2 s
  budget truncated the JSON and degraded brand-only product queries («Mac Book
  pro») to `out_of_scope`.
  Spec 010 (2026-12-27): conversation messages are ordered user-before-assistant
  on a shared timestamp (`CASE role WHEN 'user' THEN 0 ELSE 1 END`), and
  `add_exchange` writes the assistant at `now + 1 µs`; the random-id tie-break
  could put the assistant first and render «Sin respuesta registrada».
  Spec 011 (2026-12-27): CI is `lint` → (`image` ‖ `regression`) →
  (`smoke` ‖ `ui-smoke`, headless Chromium) → `image-verified`; each push pushes
  an immutable `ghcr.io/royflo360/finalproject-rgfr:sha-<commit>` image and the
  gate promotes it to `:verified` (`:latest` on `main`) only when every test job
  passed. Nine `I001` import-order errors were fixed; `playwright` is in the
  `ui` dependency group; `tests/test_ci_workflow.py` pins the graph.
  Spec 012 (2026-12-27): the «Probar ejemplo» toggle painted ON but the chips
  stayed hidden because `python -m http.server` sent no `Cache-Control` and the
  browser paired a fresh `index.html` with a cached pre-spec-008 `app.js`. Fix:
  `src/customs_rag/ui_server.py` (`NoStoreRequestHandler` → `Cache-Control:
  no-store`, conditional headers dropped, module MIME pinned) serves the UI in
  `docker-compose.yml` (`web`) and the CI `ui-smoke` job; `ui/` unchanged.
  Spec 013 (2026-12-29): product named **PACA — Product Analysis & Classification
  Agent**; `src/customs_rag/shared/product.py` constants, UI title/lockup,
  OpenAPI `info.title`.
  Spec 014 (2026-12-29): user-approved logo (`mockups/logos/PACA Logo.jpeg`)
  vectorized to `ui/paca-logo.svg` (home screen empty state), `ui/paca-emblem.svg`
  (top-bar mark) and `ui/paca-favicon.svg`; `.svg` served as `image/svg+xml`.
  Spec 015 (2026-12-29): every classification call writes one plain-text agent
  trace log `<level>-<timestamp>.txt` into `evals/logs_agent_trace/`
  (`info`/`warning`/`error` prefix, sections `SESSION`, `AUDIT TRAIL`, `RESULT`,
  `ISSUES`) under `evals/example_run_completition.txt`'s layout;
  `customs_rag.observability.agent_trace.AgentTraceSink` +
  `customs_rag.api.agent_trace.AgentTraceMiddleware`, settings
  `AGENT_TRACE_LOG_ENABLED`/`AGENT_TRACE_LOG_DIR`, compose mount
  `./evals/logs_agent_trace:/srv/agent-traces`; tests in
  `tests/unit/test_agent_trace.py` (suite 573).
  Spec 016 (2026-12-29): prompt-injection and meta-instruction refusal in the
  scope gate (`PROMPT_INJECTION_PATTERNS`, `prompt_injection_intent`,
  `reason_code=prompt_injection`, zero provider calls); the classifier prompt
  is `scope_gate/v2`; function words join `STOPWORDS`.
  Spec 017 (2026-12-29): guarded Logfire export (`observability/logfire.py`,
  `LOGFIRE_ENABLED`/`LOGFIRE_TOKEN`/`LOGFIRE_SERVICE_NAME`, `LogfireTraceSink`
  with redaction).
  Spec 018 (2026-12-29): Redis exact + semantic response cache
  (`classification/cache.py`, `CACHE_LOG_ONLY`, `generation.cache_hit`).
  Spec 019 (2026-12-29): `RERANK_ENABLED` default `true` (lazy optional
  cross-encoder, no-op with `reranker_unavailable` warning when absent).
  Spec 020 (2026-12-29): migration `0004_request_log_context` (`request_log.`
  `query_text`/`result_code`), `evals/review_feedback.py`,
  `scripts/export_review_cases.py`.
  Spec 021 (2026-12-29): `.github/workflows/quality.yml` (dispatch + weekly
  schedule: `performance` marker + mutmut decision-logic scope),
  `tests/evals/test_golden_thresholds.py` (`@real_data` + `@postgres`).
  Spec 022 (2026-12-29): `observability/usage_ledger.py`, `metrics.py`,
  `GET /v1/usage`, `GET /v1/metrics`.
  Spec 023 (2026-12-30, implemented 2027-01-01): bounded, feature-flagged
  classification agent with read-only tools (`AGENT_ENABLED=false`;
  `classification/agent.py`, `classification/tools.py`,
  `LiteLLMClient.call_with_tools`, `prompts/agent/v1/`, `tool:<name>` and
  `agent` trace rows; bounds `AGENT_MAX_STEPS` 6, `AGENT_MAX_TOOL_CALLS` 6,
  `AGENT_TIMEOUT_SECONDS` 60.0, `AGENT_MAX_COST_USD` 0.06 per request;
  fallback to the deterministic pipeline on any stop reason).
  Spec 024 (2027-01-01): `_coerce_grounded_answer` + one repair turn
  (`prompts/agent/v2/`), trace log `INPUT` section (`user_query`,
  `search_query`, `query_variants`) and `TOOLS (agent calls)` section with the
  `why` phrase; the local trace file carries the query text (logs, trace_events
  and Logfire still do not).
  Spec 025 (2027-01-01): `ClassificationResponse.chosen_candidate` (the
  generator's chosen candidate, optional) so the abstained card header and
  collapsed row show the chosen candidate (e.g. 2201.10.02) instead of the
  retrieval rank-1 (2705.00.01 00) when `result` is null; UI falls back to
  rank-1 when the field is absent. Confidence/threshold/ranking unchanged.
  Spec 026 (2027-01-01): reranker activation — optional `rerank` dependency group
  (`sentence-transformers>=3.0` + CPU-only `torch` from the `pytorch-cpu` index),
  `uv sync --frozen --group rerank` in the Dockerfile, `hf_cache` compose volume
  (`HF_HOME`), `_sigmoid` in `retrieval/rerank.py` (the mmarco cross-encoder
  returns raw logits; mapped to 0..1 `rerank_score`).
  Spec 027 (2027-01-01): reranker startup prefetch (`RerankerStatus`, background
  `prefetch()` in the API lifespan when `RERANK_ENABLED=true` and
  `LLM_FAKE=false`), `GET /v1/rerank/status`, Admin Panel «Reranker
  (cross-encoder)» card polling the download progress.
- **Next steps:** the user runs live chat-LLM tests via the UI; the
  remaining non-hermetic verifications are a live Logfire export, a live Redis
  Stack round-trip, real cross-encoder inference, the `@postgres` tests, the
  golden threshold gate and a GitHub Actions dispatch of `quality.yml`.

## 2. Reference repositories (read-only)

- `../master_ai_engineering_lidr` — legacy RAG project (patterns to copy).
- `../arancel-mx` — customs data product; **`data/` holds the snapshot**.
  Its `AGENTS.md` is deliberately **ignored** as project law (user decision);
  keep its data-integrity practices (provenance, no invented facts).

### 2.1 What the legacy RAG project gave us (verified)

- Stack: Python 3.14, `uv`, FastAPI, SQLAlchemy + Alembic, Postgres 16 +
  `pgvector`, Redis (optional), Streamlit as HTTP-only client, pytest,
  structlog, Pydantic Logfire, LiteLLM.
- Layers: routers (HTTP only) → services → domain → persistence; `lru_cache`d
  lazy dependency factories (`app/dependencies.py`); `dependency_overrides` in
  tests; domain exceptions mapped in routers.
- Chunk contract: `chunk_id`, `text`, `metadata`, `token_count`; `Chunker` ABC
  with `strategy_name`; 8 strategies (structural, fixed_size, recursive,
  semantic, sentence_window, hierarchical, contextual_retrieval, propositional).
- Embeddings: OpenAI `text-embedding-3-small`, 1536 dims, batch 100.
- Vector store: `documents` 1–N `chunks`; `embedding Vector(1536)` nullable;
  `metadata JSONB` GIN; HNSW `vector_cosine_ops` m=16 ef_construction=128
  ef_search=40; FTS `content_tsv` + GIN.
- Retrieval: hybrid vector + lexical → RRF (k=60) → multilingual cross-encoder
  rerank → context assembler → grounding gate.
- Query reformulation (`app/generation/rag/query_reformulator.py`): one LLM call
  → structured `EstimationQuery` (summary, search_query, optional sector,
  technologies, project_year, confidence, source); fallback to truncated text
  with capped confidence; optional fields used as retrieval filters. No
  multi-query/HyDE in legacy.
- Observability in legacy: **structlog + Pydantic Logfire only**; no Sentry,
  Langfuse, OpenTelemetry or Prometheus. Error tracking = structured events +
  Logfire + (here) `trace_events`.
- Rules pattern: `docs/` descriptive, `rules/` prescriptive, `specs/NNN-*.md`
  decision records, `evals/` golden datasets, `tests/test_docs_links.py`.

### 2.2 What `arancel-mx` gave us (verified 2026-12-23)

**Snapshot** `../arancel-mx/data/`:
- `arancel_mx.duckdb` (39,071,744 B), `arancel_mx.csv` (20,076,196),
  `arancel_mx.json` (40,371,577), `manifest.json` (23,488),
  `official-sources.tar.gz` (20,706,652), `SHA256SUMS`.
- `dataset_version = 2026.12.23.r0001`, `schema_version = 2`,
  `effective_as_of = 2026-12-23`, `row_count = 26648`.
- `arancel_mx` view columns include: `record_id`, `record_version`,
  `is_current`, `code`, `formatted_code`, `level`, `hs2`, `hs4`, `hs6`,
  `fraccion8`, `nico2`, `nico10`, `name`, `description`, `unit_code`,
  `unit_name`, `igi_text`, `igi_kind`, `igi_value`, `ige_text`, `ige_kind`,
  `ige_value`, `ligie_version`, `dataset_version`, `record_hash`,
  `validity_basis`, dates, `primary_source_document_id`,
  `primary_source_authority`, `primary_source_url`, `source_document_ids_json`.
- Levels: hs2 97, hs4 1235, hs6 5619, fraccion8 8183, nico10 11514.
- 11,393 / 26,648 descriptions are under 25 chars (many "Las demás." / "Los
  demás.") → coarse levels carry the text; **chunk all levels**.
- Auxiliary views: `arancel_mx_national_notes` (266 rows: chapter,
  note_number, text, effective dates, source_document_id),
  `arancel_mx_nom_requirements` (3,305 rows: fraction8, numeral,
  numeral_meaning, nom, scope, nico_json, annex_page, source_document_id),
  `source_document` (11 rows).
- **GIR / Reglas Complementarias are NOT in the DuckDB.** They are in
  `official-sources.tar.gz` → `official-sources/ligie-consolidated.pdf`
  (894 pages, Última Reforma DOF 29-12-2025); GIR + complementary rules around
  **pages 848–850** (verified by reading the PDF). Need a GIR extractor.
- `arancel-mx` code is **Apache-2.0**; ship `NOTICE` with attribution; review
  its `TERMS.md` for the data.
- Reusable parsers (copy into this repo, **not** a dependency):
  `parsers/{workbooks,profiles,nom_annex,decrees,documents,legal_operations,legal_tariff_operations}.py`,
  `domain/normalization.py`, `pipeline/hierarchy.py`, reconciliation modules,
  DuckDB schema constants.
- Exclude from corpus: `nico_proposal*`, `nico_version`/amendments (historical),
  `weighted_tariff_indicator` (analytic).

## 3. Decisions (all made 2026-12-23)

| Topic | Decision |
| --- | --- |
| Architecture | **Modular monolith** at system level + **hexagonal selectively** inside AI-facing modules (`corpus`, `retrieval`, `classification`). Modules: `corpus`, `retrieval`, `classification`, `observability`, `shared`, `api`, `ui`, `evals`. One-way deps; module internals private; ports are core-owned Protocols with real adapters + test fakes. See `plan.md` §4.0. |
| Embeddings | OpenAI `text-embedding-3-small`, 1536 dims (Spanish supported). Alternatives (e5-large 1024, bge-m3 1024, e5-base 768, jina-v3 1024) are not 1536-native. |
| LLM | DeepSeek flash primary, **gpt-6-luna** fallback ($0.10/M in, $0.50/M out, $0.01/M cached in). LiteLLM for routing/fallback; native structured output (`response_format: json_schema`); `instructor` **optional** (add only if validation retries become painful). |
| Chunking | Principal `hierarchical_structural`, **all levels** hs2..nico10, ancestor path in text. Comparison strategies exist but stay internal. |
| Rates | **Option B — metadata only**, never embedded. Resolved from the record at answer time with `rate_effective_from/to`. Rate questions use a structured JSONB filter path. |
| Corpus | `arancel_mx` hierarchy + national notes (266) + NOM requirements (3,305) + GIR/complementary rules + uploaded docs. |
| Formats | XLSX, PDF, HTML, DOCX, CSV, JSON, TXT + DuckDB read-only. |
| Ingestion | In-process background task; **auto-runs on first Docker start**; re-triggerable from UI/API; SHA-256 idempotency; replace snapshot vs append docs; failed run leaves active snapshot untouched. |
| Storage | Postgres 16 + pgvector; HNSW default (cosine ops); JSONB metadata; FTS Spanish; tables: `documents`, `chunks`, `ingest_runs`, `dataset_snapshots`, `trace_events`, `review_decisions`, `conversations`, `conversation_messages` (chat persistence shares the existing `postgres` service; no separate DB). |
| Caching | **Redis enabled** (exact + semantic, `redis/redis-stack` RediSearch) with provider prompt caching as fallback; Redis off critical path. |
| Observability | structlog + Pydantic Logfire (same as legacy); traces persisted in Postgres **and** Logfire; no dedicated error vendor. Query text **redacted** before Logfire export. |
| UI | **JS web client in the browser** (2026-12-24, replaces Streamlit), **vanilla ES modules with no build step**, Spanish UI, English code/docs; two tabs: Customs Helper + Admin Panel; final mockup `mockups/05-estacion-v2.html` (plan §4.7); `web` service is the public port, API on loopback. |
| Chat persistence | **Server-side Postgres** (2026-12-24): `conversations` + `conversation_messages` in the existing `postgres` service; endpoints `POST /v1/conversations`, `GET /v1/conversations?days=7`, `GET /v1/conversations/{id}`, `POST /v1/conversations/{id}/messages`; `POST /v1/classify` stays stateless. Plan §4.15. |
| CORS | **Enabled** (2026-12-24): explicit origin allow-list from settings (`CORS_ALLOWED_ORIGINS`), no wildcard; the browser calls the API directly. |
| Domain scope | **Domain-scope gate** (plan §4.14): only customs product-classification requests. Off-topic (recipes, restaurant picks, chit-chat) → HTTP 422 `out_of_scope` with **zero provider calls**; deterministic screen first (customs signal / corpus lexicon / off-topic patterns), tiny bounded scope classifier only for ambiguous rows. Refusals are not added to chat history or the cost panel. |
| Auth | Single-user local; no auth for now. |
| Confidence | Deterministic rubric (retrieval similarity, rerank score, candidate agreement, evidence coverage); LLM self-report advisory only; threshold + abstention. |
| Structured extraction | Confirmed for v1: typed `ClassificationQuery` with `missing_facets[]`; nothing invented. |
| Query min length | **10 visible characters** after normalization (2026-12-24, was 15); `min_length=10` in schema; API 422 `query_too_short` (`min_chars: 10`); UI inline error "La consulta debe tener al menos 10 caracteres". |
| Query reformulation | Normalize → 10-char check → **domain-scope gate** → structured extraction → rewriting into search_query + description-level + heading-level variants + optional multi-query; **no HyDE / no invented tariff code**; fallback to cleaned text with capped confidence. |
| Reviewer feedback | Persisted in `review_decisions`; feeds the golden set. |
| Python | 3.14. |
| Testing | TDD + BDD (Gherkin `.feature`, `@smoke`), white/gray/black box, BVA, decision tables, pairwise, state transition, contract, integration, e2e, Playwright UI, security + maintainability first-class, performance, regression, mutation. LLM mocked by default; live LLM behind `RAG_LIVE_LLM=1` / `@live_llm`. See `rules/testing.md`. |
| Documentation | Every feature needs a spec in `specs/` (no spec, no code); docs/README updated in the same change. See `rules/documentation.md`. |
| `arancel-mx` reuse | Copy code in and modify; not a dependency. |
| Prompts | Top-level `prompts/` folder: `prompts/<use_case>/<version>/<role>.j2`, one file per role, Jinja2 + `StrictUndefined`, versioned by directory, rendered by `shared/prompt_loader.py`, `prompt_version` echoed in responses. Prompt edit = one `.j2` file change. No f-string prompts. |
| Legacy cross-cutting practices | Adopted in `plan.md` §4.13: dependency factories + `dependency_overrides`, no import-time I/O, domain exceptions mapped in routers, `response_model` law, `/v1/health` liveness + `/v1/health/ready` readiness, per-service healthchecks, entrypoint migrations, usage ledger, idempotency key, Redis runtime toggles, exact+semantic cache (`log_only`), bounded retries/timeouts, input/output guardrails (moderation optional via `MODERATION_ENABLED`, off by default), CORS allow-list (browser UI), never-logged list, input caps table, route contract check, docs link test, container boundary test, `.dockerignore`, CI job order, evals CLI, smoke script, startup validation, request_id/trace_id correlation. |

All §9 gaps were **adopted 2026-12-23**: `NOTICE` at M1; upload limits (max
file size, allow-list, zip-bomb guard); generic recursive/fixed chunker for
uploaded docs (comparison strategies internal); endpoint list (`POST /v1/classify`,
`GET /v1/health`, `GET /v1/health/ready`, `POST /v1/ingest`, `GET /v1/ingest/{id}`,
`GET /v1/chunks/{id}`, `GET /v1/trace/{id}`, `POST /v1/reviews/{request_id}`,
rate-filter param) + degradation matrix; ~50-case golden set with
recall@k/MRR/top-1/top-3/abstention precision/citation coverage; reranker
`cross-encoder/mmarco-mMiniLMv2-L12-H384-v1` lazy + flag-disabled + fake in
default suite; idempotency by SHA-256 with status `unchanged`; transactional
snapshot swap; M1 ships `LICENSE`, `NOTICE`, `.env.example`, `.gitignore`,
`AGENTS.md`, `README.md`, `uv.lock`, `.github/workflows/ci.yml`.

## 4. Planned answer contract (example, dummy values shaped by real snapshot)

Full JSON with variants/extracted/justification/citations/confidence/review/trace
is in `plan.md` §4.11. Compact shape:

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
    "variants": ["leche en polvo descremada", "leche en polvo o en pastillas"],
    "extracted": {
      "product_terms": ["leche en polvo", "descremada"],
      "material": null, "use": null, "presentation": "polvo",
      "brand_or_model": null, "origin_country": null,
      "destination_regime": "import", "hinted_codes": [],
      "rate_question": false,
      "missing_facets": ["material", "use", "origin_country"]
    },
    "source": "llm", "confidence": 0.8
  },
  "result": {
    "code": "04021001", "formatted_code": "0402.10.01", "level": "fraccion8",
    "description": "Leche en polvo o en pastillas.",
    "path": [
      {"level": "hs2", "code": "04", "description": "Leche y productos lácteos; ..."},
      {"level": "hs4", "code": "0402", "description": "Leche y nata (crema), ..."},
      {"level": "hs6", "code": "040210", "description": "En polvo, gránulos ..."},
      {"level": "fraccion8", "code": "04021001", "description": "Leche en polvo o en pastillas."}
    ],
    "rates": {
      "igi": {"text": "45", "kind": "ad_valorem", "value": 45.0},
      "ige": {"text": "Ex.", "kind": "exento", "value": 0.0},
      "unit": "Kg", "rate_effective_from": "2022-12-12",
      "rate_effective_to": null, "validity_basis": "legal"
    },
    "dataset_version": "2026.12.23.r0001", "ligie_version": "LIGIE-2022"
  },
  "candidates": [
    {"rank": 1, "code": "04021001", "formatted_code": "0402.10.01", "score": 0.91, "rerank_score": 0.87, "reason": "..."},
    {"rank": 2, "code": "04021099", "formatted_code": "0402.10.99", "score": 0.62, "rerank_score": 0.41, "reason": "..."}
  ],
  "justification": {
    "summary": "...",
    "steps": [
      {"step": 1, "claim": "...", "evidence_chunk_ids": ["chunk_04_note_1"], "citation_ids": ["cit_01"], "rule_id": "GIR-1"}
    ]
  },
  "citations": [
    {"citation_id": "cit_01", "chunk_id": "chunk_04_note_1", "kind": "national_note", "...": "..."}
  ],
  "confidence": {
    "score": 0.84, "band": "high", "threshold": 0.70,
    "components": {"retrieval_similarity": 0.88, "rerank_score": 0.87, "candidate_agreement": 0.75, "evidence_coverage": 1.0},
    "rationale": "..."
  },
  "missing_evidence": [],
  "related_requirements": {"noms": [], "national_notes": [], "gir_rules": []},
  "guardrails": {"input": "pass", "retrieval": "pass", "output": "pass", "citation_coverage": 1.0, "unsupported_claims_removed": 0},
  "review": {"required": true, "state": "pending", "endpoint": "POST /v1/reviews/req_01JQ8Z4K9M2T", "disclaimer": "Sugerencia de apoyo a la revisión humana. No constituye una determinación legal ni una clasificación arancelaria vinculante."},
  "generation": {"model": "deepseek-flash", "fallback_used": false, "prompt_version": "classify-v1", "tokens_in": 4210, "tokens_out": 512, "cost_usd": 0.0009, "cache_hit": "miss"},
  "trace": {"latency_ms": 1840, "stages_ms": {"reformulate": 310, "retrieve": 120, "rerank": 240, "generate": 1050, "guard": 120}, "retrieved_chunk_ids": []}
}
```

Variants: `status: "abstained"` (result null, band `insufficient`, `missing_evidence`
populated) and `status: "no_evidence"` (empty retrieval, candidates `[]`, retry
guidance). Every `justification.steps[].claim` must cite a chunk; uncited claims
are stripped by the output guardrail.

## 5. Files in this repo (what exists now)

- `plan.md` — draft v3 + 2026-12-24 updates: purpose, reference context,
  scope, architecture (§4.0 modules/ports, §4.1-4.10
  pipeline/retrieval/UI/observability/docker/ingest), §4.11 answer contract,
  §4.12 review record, §4.13 legacy cross-cutting practices + gotchas
  discipline, **§4.14 domain-scope gate**, migration, milestones M0–M12,
  decisions log (§7), closed open-questions (§8), gaps (§9).
- `mockups/` — UI design references (committed in `fadc430`):
  `05-estacion-v2.html` + `v2/app.css` + `v2/app.js` are the **final** UI
  mockup (two tabs, chats sidebar, Design C «Pestañas», Admin preferences,
  dark/light); `05-answer-styles.html` shows the three answer-card designs
  (A, B, C); `01`–`04`, `05-estacion-clasificacion.html`, `index.html`,
  `shared/*` are frozen history and must not be modified.
- `docs/README.md`, `docs/decisions.md`, `docs/decisions/0000-template.md`,
  `docs/architecture.md`, `docs/classification.md`, `docs/data-model.md`,
  `docs/data-flows.md`, `docs/pipeline.md`, `docs/chunking.md`, `docs/retrieval.md`,
  `docs/observability.md`, `docs/operations.md`, `docs/technologies.md`,
  `docs/migration.md`, `docs/glossary.md`, `docs/contract/ui-consumed-routes.json`.
- `rules/README.md`, `rules/testing.md`, `rules/documentation.md`, `rules/development.md`,
  `rules/api.md`, `rules/pipeline.md`, `rules/data.md`, `rules/chunking.md`,
  `rules/retrieval.md`, `rules/security.md`, `rules/qa.md`, `rules/closeout.md`.
- `specs/README.md`, `specs/TEMPLATE.md`, `specs/001-repo-skeleton.md` through
  `specs/022-usage-ledger-and-metrics.md` (all Implemented).
- Code: `pyproject.toml`, `uv.lock`, `.python-version`, `src/customs_rag/`
  (`shared`, `observability`, `api`, `corpus`, `retrieval`, `classification`),
  `ui/index.html`, `ui/app.css`, `ui/app.js`, `ui/api.js`, `ui/answer-view.js`,
  `ui/prefs.js`, `ui/paca-*.svg`, `prompts/` (scope_gate at v2, query_reformulation
  and classification at v1), `evals/golden_set.json`, `evals/run.py`,
  `evals/thresholds.json`, `evals/review_feedback.py`, `alembic/versions/0001_baseline.py`,
  `0002_corpus.py`, `0003_conversations_reviews_traces.py` (revision
  `0003_conversations`), `0004_request_log_context.py`, `scripts/ingest_snapshot.py`,
  `scripts/e2e_no_llm.py`, `scripts/check_contract.py`,
  `scripts/export_review_cases.py`, `tests/` (unit, integration, contract, security,
  maintainability, performance, bdd, ui, evals, `tests/integration/test_postgres_store.py`,
  `tests/test_docs_links.py`, `tests/test_quality_workflow.py`).
- Container/CI: `Dockerfile`, `docker-compose.yml`, `docker-entrypoint.sh`, `.dockerignore`, `.github/workflows/ci.yml`, `.github/workflows/quality.yml`.
- Repo hygiene: `README.md`, `LICENSE` (Apache-2.0), `NOTICE`, `.env.example`.
- `.codewhale/instructions.md` — project instructions (read `plan.md` first,
  reference repos read-only, no code before approval, spec-first).
- `AGENTS.md` — this file.
- `.codewhale/` — local agent state, now fully ignored (`.codewhale/` in
  `.gitignore`); `instructions.md` was untracked with `git rm --cached`.

## 6. Working protocol for the next agent

1. Read `plan.md` and `rules/testing.md` + `rules/documentation.md` before
   acting. Do not write code until the user signs off on the plan.
2. Every feature: spec in `specs/NNN-<slug>.md` (status Draft → Accepted →
   Implemented with real evidence) before code; tests in the required
   categories; docs/rules updated in the same change.
3. Never invent dataset facts; read from the snapshot and record
   `dataset_version`. No LLM output presented as a legal determination.
4. Reference repos are read-only: never edit `../arancel-mx` or
   `../master_ai_engineering_lidr`.
5. Evidence, not assertions: paste commands and output; no passing claim without
   a run. Default tests hermetic; live LLM only behind `RAG_LIVE_LLM=1`.
6. Git: origin is `https://github.com/RoyFlo360/finalproject-rgfr.git`.
   Git history is established and branch `final-proj-v1` is pushed; never
   force-push, never commit secrets.
7. When a trap bites twice, append a numbered entry to §7 (gotchas). Never
   renumber or delete an entry; mark fixed ones with the commit/spec.

## 7. Gotchas that have already bitten

Numbered, append-only (legacy project reached 117; this list starts at 1).
One line of symptom, the cause, the rule that prevents it, the file that
enforces it. Rule of thumb: if it can bite twice, it becomes a gotcha.

1. **Healthcheck in the Dockerfile marks the UI unhealthy.** One image serves
   both API and the web UI (was Streamlit); a `HEALTHCHECK` probing port 8000
   runs inside the UI container. Probes live per service in `docker-compose.yml`.
2. **`.gitignore` does not untrack a file.** Adding `.codewhale/` to
   `.gitignore` left `.codewhale/instructions.md` tracked; it needed
   `git rm --cached`. Enforcement: `git ls-files` review, not the ignore file.
3. **Leaf-only chunking under-retrieves.** 11,393 of 26,648 descriptions are
   under 25 characters (many "Las demás."); the text lives on the coarse levels.
   Rule: chunk all levels (`hs2`..`nico10`) with the ancestor path in text.
4. **Embedding rates makes re-embedding mandatory on every rate change.** Rule:
   rates live in metadata only (option B); resolve from the record at answer
   time with `rate_effective_from/to`. See `plan.md` §4.4.
5. **A mutated default reaches a real model.** In mutation runs and hermetic
   tests, an autouse fixture stubs the dependency factories; the real model is
   only reachable behind `RAG_LIVE_LLM=1`.
6. **`alembic downgrade base` leaves an empty `alembic_version` table.** Asserting
   the table is gone fails; assert its rows are empty instead. Enforced by
   `tests/integration/test_migrations.py`.
7. **Alembic revision ids longer than 32 characters fail on Postgres.**
   `version_num` is `varchar(32)`; `0003_conversations_reviews_traces` was 33
   characters and failed on real Postgres. Rule: keep revision ids ≤ 32
   characters; use `0003_conversations` (file name may differ).
8. **An in-memory fake that upserts by dict key hides a Postgres
   `UniqueViolation`.** `IngestionService` writes a placeholder snapshot and
   re-creates the same id at index time; `create_snapshot` must upsert
   (`ON CONFLICT (id) DO UPDATE`). Enforced by
   `tests/integration/test_postgres_store.py`.
9. **Deterministic document ids (`doc_node_<code>`) re-used across dataset
   versions.** `ON CONFLICT DO NOTHING` left new snapshots with zero documents;
   `replace_chunks` deletes incoming ids then re-inserts. Enforced by the same
   test module (add a case there if one is missing — follow-up, do not edit
   tests from a docs change).
10. **`websearch_to_tsquery` ANDs terms.** Natural-language queries matched
    nothing; lexical search must OR the Spanish lexemes (`tsvector_to_array` +
    `|| ' | '` → `to_tsquery`). See `docs/retrieval.md`.
11. **Averaging vector similarity over top-k dragged a correct top-1 hit
    (cosine 0.60) to 0.48 and abstained.** Confidence uses the best candidate's
    similarity and ordered top-2 agreement. See `docs/classification.md`.
12. **Factory singletons matter in production.** Without them every request
    rebuilt `ClassificationService` and the idempotency/scope-classifier caches
    were useless. Factories in `src/customs_rag/shared/dependencies.py` are
    process singletons.
13. **The image build needs `README.md`, `LICENSE` and `NOTICE`.** `uv sync
    --frozen` builds the project and reads `readme` + `license-files` from
    `pyproject.toml`; the first `docker compose up --build` failed with
    `failed to open file /srv/app/README.md`. The Dockerfile now copies them.
14. **A file that exists in git but not in the image is invisible until a
    request hits it.** `prompts/` was never COPYed into the image: the API
    logged `PromptNotFoundError: prompt not found:
    query_reformulation/v1/system.j2` on every consult (500), and the UI painted
    that as "API no disponible". The Dockerfile now copies `prompts/`;
    `tests/test_docker_setup.py` asserts `COPY prompts/ ./prompts/`.
15. **Compose interpolation reads the host `.env`.** A host
    `AUTO_INGEST_ON_START=false` shadowed `${AUTO_INGEST_ON_START:-true}` in
    compose; the compose toggle is now `DOCKER_AUTO_INGEST_ON_START` so a host
    setting can never disable first-start ingestion by accident.
16. **An abstained answer was forced red and hid its candidate code.**
    `confidenceState()` in `ui/app.js` mapped `abstained || band ===
    'insufficient'` to `low`, so a 65 % abstention (50–74 % yellow band) showed
    red `CONFIANZA INSUFICIENTE`, and the header showed `—` because `result` is
    null. Rule: paint bands from the numeric score and show the rank-1
    candidate with the tag `Candidato principal · sin sugerencia` — now in
    `ui/answer-view.js`, tested by `tests/ui/js/answer_view.test.mjs`
    (run through `tests/unit/test_ui_answer_view.py`).
17. **512 output tokens truncates the reformulation JSON into a silent
    fallback.** `finish_reason=length` cut the JSON mid-string; the parse
    failed and `query.source` became `fallback` (no variants, retrieval missed
    `6109.10.03` for «Camisetas de algodon»). Rule: reformulation uses
    `max_tokens=min(1024, LLM_MAX_OUTPUT_TOKENS)`; `LiteLLMClient` treats
    `finish_reason=length` as a failure so the next model is tried. Tests:
    `test_query_processing.py::test_reformulation_leaves_token_headroom_for_truncation`,
    `tests/unit/test_litellm_client.py`.
18. **The fallback model rejects the primary model's parameters.**
    `gpt-6-luna` raises `UnsupportedParamsError` for `temperature=0` while
    reasoning is active and `BadRequestError` for `strict: true` schemas that
    lack `additionalProperties: false` (Pydantic omits it). Rule: per-model
    kwargs in `LiteLLMClient` — reasoning models get `reasoning_effort="none"`
    and `strict: false`. Test: `tests/unit/test_litellm_client.py`.
19. **16 output tokens truncates the scope classifier into a silent refusal.**
    `ScopeGate._classify` called the classifier with `max_tokens=16` and
    `timeout=2.0`; the real provider spends 37–93 completion tokens, so both
    models hit `finish_reason=length`, the gate raised `LLMUnavailableError`
    internally, degraded to `out_of_scope` for ungrounded queries, and
    «Mac Book pro» returned 422 `out_of_scope`. Rule: the classifier budget is
    `SCOPE_GATE_MAX_TOKENS` (256) and `SCOPE_GATE_TIMEOUT_SECONDS` (10.0 s).
    Tests: `tests/unit/test_scope_gate.py::test_ambiguous_brand_query_is_classified_in_scope_with_a_real_budget`,
    `test_scope_classifier_budget_comes_from_settings`.
20. **Same-timestamp messages + random id tie-break puts the assistant first.**
    `add_exchange` wrote user and assistant with one `created_at`; the read
    ordered `created_at ASC, id ASC` on random `msg_<uuid>` ids, so the API
    could return `[assistant, user]` and the UI rendered «Sin respuesta
    registrada para esta consulta.» for a consult whose answer existed. Rule:
    read order is `created_at ASC, CASE role WHEN 'user' THEN 0 ELSE 1 END,
    id ASC` and the assistant is written at `now` + 1 µs. Tests:
    `tests/integration/test_conversation_ordering.py`. Spec 010.
21. **A cached `app.js` + fresh `index.html` turns a preference switch into a
    CSS-only toggle.** `python -m http.server` sends `Last-Modified` without
    `Cache-Control`, so browsers heuristically cache the ES modules. After spec
    008 shipped the demo-chip toggle, the browser kept the old `app.js` (no
    `data-toggle-demo-chips` listener): the switch painted purple through the
    `:checked` CSS rule, nothing persisted, and `[data-demo-chips]` stayed
    `hidden`. Reproduced with the pre-008 `app.js` on `127.0.0.1:8599`. Rule:
    the UI static server is `python -m customs_rag.ui_server`, which sends
    `Cache-Control: no-store` and drops conditional request headers. Tests:
    `tests/unit/test_ui_server.py` (header, full-body on `If-Modified-Since`,
    compose and CI serve commands). Spec 012.
22. **A RediSearch TAG query with `-` or `:` in the value is a syntax error.** The
    semantic cache first queried `@bucket:{classify-v1:none}=>[KNN …]`; `-` and
    `:` are TAG operators, so live Redis Stack answered `Syntax error at offset
    17 near classify` (`cache_unavailable` on every miss; only exact hits
    worked). Rule: hash the bucket into a hex tag (`bucket_tag()` in
    `src/customs_rag/classification/cache.py`) for both `HSET` and `FT.SEARCH`.
    Test: `tests/unit/test_response_cache.py::test_bucket_tag_is_a_redisearch_safe_token_for_real_buckets`.
    Spec 018.
23. **redis-py 8 returns the RediSearch RESP3 dict reply, not the legacy list.**
    `FT.SEARCH` returned `{total_results, results: [{extra_attributes: {…}}]}`;
    the list-shaped parser (`[count, key, [field, value, …]]`) returned `None`
    and semantic hits silently missed. Rule: `_parse_search_reply` handles both
    shapes. Test: `tests/unit/test_response_cache.py::test_semantic_hit_parses_the_resp3_dict_reply_shape`.
    Spec 018.
24. **The reranker downloaded its weights on the first request, not at startup.**
    `CrossEncoderReranker._get_model()` was lazy, so a fresh `hf_cache` volume made
    the first classification call pay the ~470 MB download. Rule: when
    `RERANK_ENABLED` and not `LLM_FAKE`, the API lifespan prefetches in a background
    thread (`prefetch()`, progress via a tqdm subclass on the `Downloading` bar),
    state is exposed at `GET /v1/rerank/status` and shown in the Admin Panel card;
    prefetch failures are logged and the fused order is used. Tests:
    `tests/integration/test_rerank_status_api.py`, `tests/unit/test_rerank.py`.
    Spec 027.

## 8. Open items

No open design questions. Backend design is closed, the UI questions were
settled 2026-12-24, and milestones M1–M11 are implemented (specs 001–022,
branch `final-proj-v1` pushed, PR #1 open against `main`). The two UI choices
from plan §8 are recorded here for reference:

1. **Production UI stack** — **vanilla ES modules**, no build step.
2. **Chat persistence** — **server-side Postgres** tables `conversations` +
   `conversation_messages` in the existing `postgres` service, with the chat
   endpoints in `plan.md` §4.15. The mockup's `localStorage` is mockup-only.

Next steps: the user runs the live chat-LLM tests via the UI; real
`docker compose up` is verified (2026-12-25, four healthy services). All items
previously listed as not implemented (Logfire export, Redis exact + semantic
cache, reranker default-on, review feedback into the golden set, mutation and
performance CI jobs, usage ledger and metrics) landed in specs 016–022.

## 9. Useful facts for verification

- Snapshot level counts: `select level, count(*) from arancel_mx group by 1`
  → hs2 97, hs4 1235, hs6 5619, fraccion8 8183, nico10 11514.
- Example row: `04021001` → "Leche en polvo o en pastillas.", IGI 45
  ad_valorem, IGE Ex., unit Kg; `04021099` → "Las demás.", IGI compuesta.
- NOM example: fraction 04021001 → `NOM-222-SCFI/SAGARPA-2018` numeral 1,
  annex page 481, scope "Únicamente: Leche en polvo o deshidratada descremada."
- GIR PDF: `../arancel-mx/data/official-sources.tar.gz` →
  `official-sources/ligie-consolidated.pdf` pages ~848–850.
- `arancel-mx` license: Apache-2.0.
- Legacy pytest/CI workflow: `.github/workflows/ci.yml` (`lint` → `image` ‖
  `regression` → `smoke` ‖ `ui-smoke` → `image-verified`; spec 011).
