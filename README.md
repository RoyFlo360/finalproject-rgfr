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

## Pipeline (classification request)

Fixed, deterministic sequence inside `ClassificationService.classify`
(`src/customs_rag/classification/service.py`); no agent loop, no tool calls —
three bounded structured LLM calls at most (`scope_gate` only for ambiguous
queries, `query_reformulation`, `classification`).

```mermaid
flowchart TD
    A[user_input] --> B[normalize_min_length]
    B -->|too short| BX[422 query_too_short]
    B --> C[scope_gate]
    C -->|out_of_scope| CX[422 out_of_scope zero provider calls]
    C --> D[cache_lookup]
    D -->|cache hit| DX[stored response with current ids]
    D -->|miss| E[query_reformulation_llm_call]
    E --> F[embed_and_hybrid_retrieve]
    F --> G[rrf_fuse]
    G --> H[rerank]
    H --> I{no_evidence_check}
    I -->|empty candidates| IX[status no_evidence abstain no generation call]
    I -->|candidates| J[grounded_generation_llm_call]
    J --> K[output_guardrails]
    K --> L[confidence_rubric]
    L --> M{threshold_abstain_check}
    M -->|below threshold| MX[status abstained result null]
    M -->|at or above threshold| N[status answered result from metadata]
```

```text
user_input
  -> normalize_min_length
  -> scope_gate
  -> cache_lookup
  -> query_reformulation_llm_call
  -> embed_and_hybrid_retrieve
  -> rrf_fuse
  -> rerank
  -> no_evidence_check
  -> grounded_generation_llm_call
  -> output_guardrails
  -> confidence_rubric
  -> threshold_abstain_check
  -> response
```

| Phase | What it does |
| --- | --- |
| `user_input` | `POST /v1/classify` (stateless) or `POST /v1/conversations/{id}/messages` (persisted exchange); correlation ids assigned, body validated against `ClassificationRequest` (`extra="forbid"`). |
| `normalize_min_length` | Strips invisible characters, collapses whitespace; visible length below 10 → 422 `query_too_short` (no provider call). Idempotency lookup on `sha256(key + "\x00" + normalized)`. |
| `scope_gate` | Deterministic screen (`customs_signal`, `product_grounding`, `prompt_injection_intent`, `off_topic_intent`) first; a tiny bounded classifier only for ambiguous rows. Refusal → 422 `out_of_scope`, zero provider calls. Prompt-injection intent without a customs signal is refused deterministically as `reason_code=prompt_injection`. |
| `cache_lookup` | Redis exact + semantic response cache (bucket = `PROMPT_VERSION` + canonical `rate_filter`). A hit returns the stored response with current ids, `generation.cache_hit="hit"` and a `cache` trace stage; no reformulation, retrieval or generation. Errors degrade to a miss. |
| `query_reformulation_llm_call` | One structured LLM call returns `search_query`, 1–3 `variants`, extracted `ClassificationQuery` facets and confidence. Nothing invented; on LLM failure the cleaned text is used (`source="fallback"`, confidence capped at 0.5). |
| `embed_and_hybrid_retrieve` | Each distinct variant is embedded once; for each, vector search (HNSW cosine) and lexical search (Spanish FTS, OR over lexemes) run with `limit = top_k*4`. A `rate_filter` uses the structured JSONB path instead and makes no embedding call. |
| `rrf_fuse` | Reciprocal rank fusion (`k = 60`) over all result lists; rank-based, no score normalization. |
| `rerank` | Cross-encoder reranks the top `top_k*3` down to `top_k` (default 8) when active; a no-op keeps the fused order when `sentence_transformers` is absent or `RERANK_ENABLED=false`. |
| `no_evidence_check` | Retrieval guard: empty candidate list → `status="no_evidence"`, `abstained=true`, `result=null`, `candidates=[]`, retry guidance in `missing_evidence`, `confidence.band="insufficient"`, no generation LLM call. In short: it's the "we found zero evidence, so say so honestly and stop" guard — it guarantees we never call the generation LLM on an empty context, and it leaves the user with a retry hint instead of an invented code. |
| `grounded_generation_llm_call` | One structured LLM call over the retrieved chunks returns `summary`, `steps[]` (each with `evidence_chunk_ids`), `chosen_chunk_id` and `missing_evidence[]`. A schema failure falls back to a retrieval-only answer. |
| `output_guardrails` | Validates the output schema; keeps only steps whose evidence ids exist among the retrieved chunks; removes and counts unsupported claims; builds `citations[]` with provenance and links them to the steps. |
| `confidence_rubric` | Deterministic score: `0.40*retrieval_similarity + 0.30*rerank_score + 0.15*candidate_agreement + 0.15*evidence_coverage`; bands `high` ≥ 0.75, `medium` ≥ 0.50, `low` < 0.50, `insufficient` when abstained. LLM self-report is advisory only. |
| `threshold_abstain_check` | Score below `ABSTENTION_THRESHOLD` (0.70) or no chosen chunk → `status="abstained"`, `result=null`, `confidence.band="insufficient"`; otherwise `status="answered"` with `result` (code, path, rates from chunk metadata). |
| `response` | `ClassificationResponse` (`answered` / `abstained` / `no_evidence`) with citations, review endpoint and trace; answers and abstentions are stored in the response cache, refusals and `no_evidence` never are; usage ledger and `request_log` updated. |

Detail: `docs/classification.md` (gate, rubric, abstention), `docs/data-flows.md`
(request flow and degradation matrix), `docs/retrieval.md` (hybrid search, RRF,
rerank, rate filter path).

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

## License

**Apache-2.0** — see [`LICENSE`](LICENSE) and [`NOTICE`](NOTICE) (attribution
for `arancel-mx`, also Apache-2.0, from which parts of the ingestion pipeline
are derived; deployment-specific details are in `docs/technologies.md`). It is
permissive: use, modify, redistribute and sell the software, including in
proprietary products, with attribution; it includes an express patent grant and
grants no trademark rights. The government customs data (LIGIE snapshot) is
consumed read-only and retains its own legal status.
