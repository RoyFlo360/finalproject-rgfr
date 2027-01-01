# Data flows

How data moves through the system. All flows below are implemented; the only
parts still pending are noted inline.

## 1. Ingestion flow

Entry points: `POST /v1/ingest` with multipart files and a `mode`
form field (`replace` or `append`), `scripts/ingest_snapshot.py` on the command
line, and the optional startup task when
`AUTO_INGEST_ON_START=true` (runs the snapshot in `SNAPSHOT_PATH` only when no
active snapshot exists). One `IngestionService` executes the stages below.
Each stage records `{stage, ok, count_in, count_out, duration_ms}` on the run.

| # | Stage | Input | What it does | Output | Failure |
| --- | --- | --- | --- | --- | --- |
| 1 | extract | DuckDB snapshot, GIR PDF, uploaded files | Read `arancel_mx`, `arancel_mx_national_notes`, `arancel_mx_nom_requirements`, `source_document`, the GIR/complementary rules from the GIR PDF, and format extractors for CSV/PDF/HTML/DOCX/JSON/TXT | typed records with source identity (document id, URL, SHA-256, page/section) | run fails, active snapshot untouched |
| 2 | clean | extracted records | Strip control characters, collapse whitespace, fallback description for empty text (keep code), drop exact duplicate chunk text hashes | `valid` / `quarantined` / `discarded` lists and a `CleanReport`; routing counts go into the run report | run fails |
| 3 | normalize | valid records | Canonical `formatted_code`; map rate kinds; keep decimal rate values only for `ad_valorem` and `exento` (else null) | normalized records | run fails |
| 4 | validate | normalized records | Level in `hs2`, `hs4`, `hs6`, `fraccion8`, `nico10`; code digits; prefix chain (`hs2 = code[:2]`, `hs4 = code[:4]` when length allows, and so on); `igi_kind` in the rate-kind set; a missing parent code fails the run | validated records | run fails (`ValidationFailedError`) |
| 5 | reconcile | validated records | Verify mode against the consolidated snapshot: every non-`hs2` node's parent exists; counts reported | reconciled records | run fails |
| 6 | chunk | reconciled records | Build chunks with the `hierarchical_structural` strategy (nodes, notes, NOM, GIR) or the generic chunker (uploads); deterministic ids; token counts; chunk hashes | `DocumentDraft` and `ChunkDraft` lists | run fails |
| 7 | embed | chunk texts | Call the `Embedder` in batches of `EMBEDDING_BATCH_SIZE` (100) | chunks with `embedding` | run fails (`EmbedderError`) |
| 8 | index | drafts with embeddings | Write documents and chunks in a transaction; rebuild the corpus lexicon for the snapshot; swap the active snapshot | `dataset_snapshots`, `documents`, `chunks`, `corpus_lexicon` rows | rollback; active snapshot untouched |

Stage detail and failure semantics are in `docs/pipeline.md`.

### Snapshot modes

- **replace** (`mode=replace`): compute SHA-256 of the DuckDB file. If the active
  snapshot has the same SHA, the run returns `status="unchanged"` with zero
  embedder calls. Otherwise insert a new `dataset_snapshots` row, load all
  documents and chunks for it, rebuild `corpus_lexicon`, and swap: the new row
  becomes `active` and the old one `superseded` (kept for audit; its chunks are
  removed by the swap). To re-embed a changed snapshot all chunks are embedded
  again — there is no single-row incremental re-embed.
- **append** (`mode=append`): add the uploaded documents and their chunks to the
  active snapshot, without changing `dataset_snapshots.state`. SHA-256 of the
  uploaded payloads is the idempotency key for uploads.

### Run lifecycle

`ingest_runs.status`: `queued` → `running` → `completed` | `failed`. An
`unchanged` run is reported as a terminal outcome with no stage work. A failed
stage marks the new snapshot row `failed`, records the stage error in the run
report and leaves the previously active snapshot (and its chunks) in place.
Synchronous execution in v1: `POST /v1/ingest` runs the pipeline in a worker
thread and returns the final `IngestReport` with HTTP 201 (no background
queue).

### GIR extraction

The GIR and Reglas Complementarias are not in the DuckDB. The GIR parser reads
the consolidated LIGIE PDF (`official-sources/ligie-consolidated.pdf`, extracted
from the tarball next to the snapshot) over printed pages 848–854 and produces
one rule per item: GIR 1–6 (`GIR-1`..`GIR-6`, printed pages 848–849) and
Complementary Rules 1–10 (`RC-1`..`RC-10`, printed pages 850–854). Running
headers and footers are stripped. "Transitorios" starts at printed page 855 and
is not extracted. If the PDF is absent the GIR stage is skipped with a stage
note and the run still completes.

## 2. Classify request flow

`POST /v1/classify` body: `query` (`min_length=10`, `max_length=2000`),
optional `idempotency_key` (max 128), optional `rate_filter`
(`igi_kind`, `ige_kind`, `igi_min`, `igi_max`). All three are `extra="forbid"`.

1. **Correlation.** The middleware assigns `request_id` and `trace_id`; both are
   echoed in headers and in the response body.
2. **Schema validation.** FastAPI validates the body against
   `ClassificationRequest`. A violation (short `query`, unknown field, wrong
   type) returns 422 `validation_error` with a sanitised `details` list.
3. **Normalize.** `normalize_query` strips invisible characters
   (U+200B–U+200F, U+2060, U+FEFF, U+00AD), collapses whitespace and trims.
4. **Minimum length.** `visible_length(normalized) < 10` (settings
   `MIN_QUERY_CHARS`) → 422 `query_too_short` with `min_chars: 10`. No
   further work, no provider call.
5. **Scope gate.** Deterministic screen first (customs signal, product
   grounding against the corpus lexicon, off-topic intent, prompt-injection
   intent), tiny bounded classifier only for ambiguous rows. An `out_of_scope`
   verdict returns 422 `out_of_scope`; the deterministic row makes zero
   provider calls. See the decision table in `docs/classification.md`.
6. **Response cache lookup (spec 018).** Only after an in-scope verdict:
   `cache.lookup(bucket, normalized)` (bucket = `PROMPT_VERSION` + canonical
   `rate_filter`). A hit returns the stored response with the current ids,
   `review.endpoint`, `generation.cache_hit="hit"` and a `cache` trace stage
   (`hit=true`, `kind` `exact`/`semantic`, `similarity`) — no reformulation,
   retrieval or generation call; the hit is booked to the usage ledger as a
   cache hit with zero tokens/cost. A miss records `cache {hit: false}` and
   continues. Refusals never touch the cache.
7. **Rate-intent detection.** Rate vocabulary (exento, %, prohibida, vigencia,
   cuota) or a caller-supplied `rate_filter` marks the request as a rate
   question. Its `rate_filter` is used for the structured JSONB retrieval path.
8. **Reformulation and structured extraction.** One LLM structured call
   returns `search_query`, 1–3 `variants`, `extracted` fields and a confidence.
   The extracted fields come only from the user's text: nothing is invented.
   Hinted codes are matched literally and validated against the corpus.
   `query.source` is `llm`. On LLM failure the cleaned text becomes
   `search_query` with `source="fallback"` and confidence capped at 0.5.
9. **Retrieval.** With a `rate_filter` the rate filter path is used: the
   JSONB filter query returns matching chunks and no embedding is made
   (`used_rate_filter=true`). Otherwise each distinct variant is embedded and
   searched by vector (HNSW cosine) and lexical (Spanish FTS) methods; lists
   are merged by reciprocal rank fusion (k=60); the top `top_k*3` are reranked
   to `top_k` when the reranker is active (the default; a no-op keeps the
   fused order when `sentence_transformers` is missing), otherwise input
   order is kept.
10. **Retrieval guard.** Empty candidates → `status="no_evidence"`,
    `abstained=true`, `candidates=[]`, `missing_evidence` with retry guidance.
    Stop here; no generation call.
11. **Grounded generation.** One LLM structured call over the retrieved
    evidence returns `summary`, `steps[]` (each with `evidence_chunk_ids` and
    optional `rule_id`), `chosen_chunk_id` and `missing_evidence[]`. With
    `AGENT_ENABLED=true` this step is `ClassificationAgent` (spec 023): a
    bounded, read-only tool loop (`AGENT_MAX_STEPS`, `AGENT_MAX_TOOL_CALLS`,
    `AGENT_TIMEOUT_SECONDS`, `AGENT_MAX_COST_USD`) over `search_corpus`,
    `get_chunk`, `get_hierarchy_path`, `get_rates`, `get_nom_requirements` and
    `get_national_notes` that produces the same `GroundedAnswer`; tool evidence
    joins the guardrail registry and any stop reason other than `completed`
    falls back to the single call. Off by default; refusals and cache hits
    never invoke the agent.
12. **Output guardrails.** Validate the structured output; keep only steps
    whose evidence ids exist among the retrieved chunks; remove and count
    unsupported claims; build `citations[]` from the evidence chunks and fill
    each step's `citation_ids`; resolve the chosen chunk.
13. **Confidence.** Deterministic rubric: `0.40*retrieval_similarity +
    0.30*rerank_score + 0.15*candidate_agreement + 0.15*evidence_coverage`,
    bands high ≥ 0.75, medium ≥ 0.50, low < 0.50, insufficient when abstained.
14. **Threshold / abstention.** Score below `ABSTENTION_THRESHOLD` (0.70) or no
    chosen chunk → `status="abstained"`, `abstained=true`, `result=null`,
    `confidence.band="insufficient"`, and `chosen_candidate` carries the chunk the
    generator chose (spec 025; the UI shows it on the abstained card header when
    present, else the rank-1 candidate). Otherwise `status="answered"` with
    `result`, `path` from `parent_path`, and `rates` resolved from the chosen
    chunk's metadata.
15. **Trace, ledger and persistence.** Each stage is recorded through the
    `TraceSink` (`scope_gate`, `cache`, `reformulate`, `retrieve`, `rerank`,
    `generate`, `guard`); the usage ledger books `classification` (cache hit →
    zero tokens/cost) and the scope classifier books `scope_gate`; the request
    is recorded in `request_log` with `query_text` and `result_code` (spec 020)
    so `POST /v1/reviews/{request_id}` can resolve it and review feedback can be
    exported; an answered or abstained response is stored in the response cache
    (spec 018). `POST /v1/classify` is stateless: no conversation is created.

### Scope gate decision table

| `customs_signal` | `product_grounding` | `off_topic_intent` | Verdict | Provider calls |
| --- | --- | --- | --- | --- |
| yes | any | any | `in_scope`, classifier skipped | normal pipeline |
| no | any | `prompt_injection` | `out_of_scope` (deterministic, spec 016) | 0 |
| no | yes | no | `in_scope`, classifier skipped | normal pipeline |
| no | yes | yes | ambiguous → scope classifier | 1 tiny LLM call |
| no | no | no | ambiguous → scope classifier | 1 tiny LLM call |
| no | no | yes | `out_of_scope` | 0 |

The `prompt_injection` row is checked after `customs_signal` (which always wins)
and before the grounding/off-topic rows: a role-play, instruction-override,
system-prompt-extraction, jailbreak or framework question with no customs
signal is refused with zero provider calls even when incidental corpus tokens
ground it (spec 016).

Classifier failure or `SCOPE_GATE_CLASSIFIER_ENABLED=false` degrades to
`product_grounding ? in_scope : out_of_scope` with `via="degraded"`.
`SCOPE_GATE_ENABLED=false` bypasses the gate (`via="disabled"`) for development
only. Definitions and the refusal contract are in `docs/classification.md`.

### Idempotency

Client-supplied `idempotency_key` on `POST /v1/classify` (and on
`POST /v1/conversations/{id}/messages`). Store key is
`sha256(idempotency_key + "\x00" + normalized_query)`. On a hit the stored
response is returned unchanged and no provider call is made. The in-process
store is a bounded FIFO of `IDEMPOTENCY_CACHE_SIZE` (256) entries; the key is
also accepted as an `Idempotency-Key` request header by CORS.

## 3. Chat flow

```
POST /v1/conversations                        -> 201 ConversationCreated {id: conv_<ulid>, created_at, name}
GET  /v1/conversations?days=7                 -> ConversationList (newest first, created_at within window)
GET  /v1/conversations/{id}                   -> ConversationDetail with ordered messages (user before its assistant)
POST /v1/conversations/{id}/messages          -> PostMessageResponse {user_message, assistant_message, answer}
```

1. `POST /v1/conversations` creates an empty conversation. `name` is
   `DD/MM/YYYY HH:MM`, server-formatted from `created_at`, no seconds.
2. `POST /v1/conversations/{id}/messages` takes `query` (same bounds as
   classify) and optional `idempotency_key`. A 422 (`query_too_short`,
   `out_of_scope`) is raised before any write: nothing is persisted and the
   consult does not appear in the history or the cost panel.
3. On success the same classification pipeline runs (steps 3–14 above), then
   the user message and the assistant message are written in one transaction
   and `conversations.message_count` is incremented in the same transaction.
   The user message is written at `now` and the assistant message at `now` + 1 µs,
   and `get_conversation` orders by `created_at ASC`, then user-before-assistant,
   then `id ASC`, so a shared timestamp can never put the assistant first
   (spec 010).
   The assistant message stores `request_id`, `classification_status`,
   `confidence_score` (0–100 integer), `result_code`, `result_description` and
   the full `answer_json` for replay without a new provider call.
4. A retry with the same `idempotency_key` returns the stored exchange and does
   not call the provider again.
5. `GET /v1/conversations?days=7` is a view, not a delete: retention is not
   limited to seven days.
6. Cost totals in the UI are computed from stored messages' `generation` fields
   (`tokens_in`, `tokens_out`, `cost_usd`).

The chat flow is implemented (spec 005; `src/customs_rag/api/routers/conversations.py`,
`PostgresClassificationRepository`).

## 4. Review and trace flows

- `POST /v1/reviews/{request_id}` stores a `review_decisions` row
  (`reviewer`, `decision` accepted|rejected|modified, optional `final_code`,
  optional `comment`). 404 when `request_id` is absent from `request_log`;
  422 on schema violation.
- `GET /v1/trace/{trace_id}` returns the `trace_events` rows for the trace,
  ordered by time; 404 when none exist.
- `GET /v1/chunks/{chunk_id}` returns the chunk text, token count and metadata;
  404 when unknown.
- `GET /v1/snapshot` returns the active snapshot summary; 404 when none.

Implemented (spec 005). `get_trace` reads `trace_events` directly, so a refused
request (no `request_log` row) is still traceable. Review decisions feed the
golden set through `evals/review_feedback.py` and `scripts/export_review_cases.py`
(spec 020): `request_log` carries `query_text` and `result_code` and the exporter
turns accepted/modified/rejected reviews into golden-set cases merged on
explicit operator command.

## 5. Degradation matrix

| Condition | Behaviour | HTTP status | Response |
| --- | --- | --- | --- |
| LLM primary fails, fallback fails, during reformulation | cleaned text as `search_query`, `query.source="fallback"`, confidence capped at 0.5; pipeline continues | 200 | normal `ClassificationResponse` with fallback query |
| LLM primary fails, fallback fails, during generation | retrieval-only outcome: candidates kept, no generated justification; `status="abstained"`, `result=null` | 200 (or 503 when the request cannot proceed — see note) | abstained response with retry guidance in `missing_evidence` |
| LLM primary fails, fallback answers | answer produced with `generation.fallback_used=true` | 200 | normal response |
| LLM unavailable when a request requires it and no retrieval-only path applies | `LLMUnavailableError` mapped to `llm_unavailable` | 503 | `{"error": {"code": "llm_unavailable", "message": "..."}}` |
| Embedder fails during a classify query | `EmbedderError` / `DependencyUnavailableError` mapped to `dependency_unavailable` | 503 | `{"error": {"code": "dependency_unavailable", "message": "..."}}` |
| Database or searcher down during retrieval | `RetrievalUnavailableError` mapped to `dependency_unavailable` | 503 | `{"error": {"code": "dependency_unavailable", "message": "..."}}` |
| Empty retrieval | retrieval guard stops before generation | 200 | `status="no_evidence"`, `abstained=true`, `candidates=[]`, `missing_evidence` with retry guidance |
| Confidence below threshold or no chosen chunk | abstention | 200 | `status="abstained"`, `abstained=true`, `result=null`, band `insufficient` |
| Scope classifier error or timeout | deterministic fallback verdict, `via="degraded"` | 200 or 422 | proceeds if grounded; else `out_of_scope` |
| Redis unavailable | response cache degrades to a miss (`cache_unavailable` warning); request proceeds uncached | unchanged | unchanged |
| Readiness probe: database or Redis down | readiness reports not ready | 503 on `/v1/health/ready` | `ReadinessResponse` with per-check results |
| LLM output fails schema validation | output guardrail rejects it; unsupported claims stripped and counted | 200 | `guardrails.output` reflects the repair |

Note on the generation row: the degraded-generation answer is a retrieval-only
abstention rather than an error whenever candidates exist; an unrecoverable
provider failure with no candidates to show surfaces as 503 `llm_unavailable`.
The exact branch is fixed by spec 004 and its tests.

## 6. First-start ingestion

When the Docker stack starts with `AUTO_INGEST_ON_START=true`, the app spawns
an in-process background task on startup that runs the snapshot in
`SNAPSHOT_PATH` (the DuckDB file) when the directory exists and there is no
active snapshot. Failures are logged and never crash startup.
`AUTO_INGEST_ON_START` defaults to `false`. Implemented in the `lifespan` in
`src/customs_rag/api/main.py` (`_auto_ingest`).
