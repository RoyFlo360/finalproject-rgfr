# Observability

Structured logs, per-request trace events, **agent trace log files**, error
capture and metrics. The stack is the same as the legacy project: **structlog +
Pydantic Logfire**, no dedicated error-tracking vendor. Implemented: the
structlog configuration (`src/customs_rag/observability/logging.py`), the
correlation middleware that binds `request_id` and `trace_id` to the structlog
contextvars, `events.emit` (`src/customs_rag/observability/events.py`), the
`TraceSink` adapters (`src/customs_rag/observability/trace_sink.py`:
`NoopTraceSink`, `FakeTraceSink`, `PostgresTraceSink`), the agent trace log
sink (`src/customs_rag/observability/agent_trace.py`: `AgentTraceSink`), the
`trace_events` table written by `POST /v1/classify` (migration
`0003_conversations`), the guarded Logfire export
(`src/customs_rag/observability/logfire.py`), the in-process usage ledger
(`src/customs_rag/observability/usage_ledger.py`), the metrics aggregation
(`src/customs_rag/observability/metrics.py`) and the read-only `GET /v1/usage`
and `GET /v1/metrics` routes (spec 022).

## Structured logging

`configure_logging(settings)` configures structlog once at app startup (never
at import):

- `JSONRenderer` when `APP_ENV=production`, `ConsoleRenderer` otherwise;
- ISO timestamps, log level, stack info, formatted exceptions;
- `structlog.contextvars.merge_contextvars` so `request_id` and `trace_id` from
  the correlation middleware appear on every event;
- level from `LOG_LEVEL` (default `INFO`).

`CorrelationMiddleware` assigns per request `request_id` (`req_` + 16 hex) and
`trace_id` (`tr_` + 16 hex), stores them on `request.state`, binds them to the
contextvars and echoes them as `X-Request-Id` and `X-Trace-Id`.

## Events

- `emit(stage, **fields)` emits a structlog event (`stage_done` on success,
  `error` on failure) and records it through the `TraceSink`.
- Agents are logged with the model, prompt version, token counts, cost and
  latency — never the payload text.
- Ingest runs log `run_id`, stage, counts and duration; classification logs
  `request_id`, `trace_id`, stage, counts, latency.
- Errors are logged as structured `error` events with the exception type and a
  truncated message (≤ 400 characters), plus request id and stage. There is no
  vendor; when Logfire is configured (token present) the FastAPI instrumentation
  captures exception spans, otherwise nothing is exported.

## Trace events

The `TraceSink` protocol (`src/customs_rag/classification/ports.py`) is
`record(trace_id, request_id, stage, data)`. Adapters in
`src/customs_rag/observability/trace_sink.py`: a Postgres sink writing
`trace_events` rows, a no-op sink, and a list-backed fake for tests.

### Classification stages

One `trace_events` row per stage, in this order:

| Stage | Typical `data` |
| --- | --- |
| `scope_gate` | decision, reason_code, via, llm_calls, cached, chars, query_hash |
| `cache` | hit (`true`/`false`), kind (`exact`/`semantic`), similarity (spec 018) |
| `reformulate` | model, prompt_version, variant count, source (`llm` or `fallback`), chars, query_hash |
| `retrieve` | variant count, candidate count, latency_ms, used_rate_filter |
| `rerank` | enabled, top_k, latency_ms, model |
| `generate` | model, fallback_used, prompt_version, tokens_in, tokens_out, cost_usd, latency_ms |
| `tool:<name>` | `why`, `results`, `latency_ms`, `status`, `args` (count), `arg_hash` (spec 023; never argument text) |
| `agent` | `steps`, `tool_calls`, `tools`, `stop_reason`, `tokens_in`, `tokens_out`, `cost_usd`, `prompt_version`, `limit` on a non-`completed` stop (spec 023) |
| `guard` | citation_coverage, unsupported_claims_removed, output (`pass` or `repaired`) |

The same stage names appear in `trace.stages_ms` of the response; `trace_id`
and `request_id` link the response, the rows and the logs. `GET /v1/trace/{trace_id}`
returns the rows ordered by time (404 when unknown). It reads `trace_events`
directly, so a refused request (422, no `request_log` row) is still traceable.

### Ingest stages

Ingest emits its own stage events (`extract`, `clean`, `normalize`, `validate`,
`reconcile`, `chunk`, `embed`, `index`) stored on the `ingest_runs` row
(`stages` JSONB), not in `trace_events`.

## Agent trace log files (spec 015)

Each call to the classification pipeline — `POST /v1/classify` and
`POST /v1/conversations/{id}/messages` — writes **one plain-text report** under
`evals/logs_agent_trace/` (setting `AGENT_TRACE_LOG_DIR`; compose mounts
`./evals/logs_agent_trace:/srv/agent-traces`).

- **File name:** `<level>-<YYYYMMDD>-<HHMMSS>-<mmm>.txt`, UTC timestamp of the
  call finish; a `-2`, `-3`… suffix resolves same-millisecond collisions.
- **Level in the name:** `info-…` answered; `warning-…` abstained
  (`abstained` / `no_evidence`) or refused (`query_too_short`, `out_of_scope`,
  `validation_error`, any 4xx); `error-…` 5xx (`llm_unavailable`,
  `dependency_unavailable`, `internal_error`).
- **Content:** the sectioned layout of `evals/example_run_completition.txt` —
  `SESSION` (route, `request_id`, `trace_id`, `started_at`, `finished_at`,
  `duration_ms`, `level`, `outcome` + HTTP status), `AUDIT TRAIL (system
  calls)` (one `[  ok  ] HH:MM:SS.mmm  stage  key=value …` line per stage with
  its own wall-clock timestamp), `RESULT` (status, code, confidence, band,
  counts, model, latency) and `ISSUES` (abstention threshold note, missing
  evidence, refusal/failure). When the bounded agent ran (spec 023) the AUDIT
  TRAIL also has one `tool:<name> why=… results=… latency_ms=… status=… args=…
  arg_hash=…` line per call and one `agent` line, `RESULT` gains `agent_tools`
  and `agent_stop`, and a non-`completed` stop adds `agent stopped: <reason>
  (<limit>) — fell back to deterministic pipeline` to `ISSUES`.
- **INPUT and TOOLS sections (spec 024):** the file starts with an `INPUT`
  section carrying `user_query`, the reformulated `search_query` and
  `query_variants` (printed in full, newlines collapsed) for operator review,
  and a `TOOLS (agent calls)` section after the audit trail listing each tool
  call with its `why` code and brief phrase (for example
  `1. get_rates  why=lookup_rates (look up IGI/IGE rates) results=1 status=ok latency_ms=1.25`).
- **Never the query text (except INPUT):** the lines carry counts, hashes, ids
  and decisions. Since spec 024 the local, git-ignored trace log file carries
  the query text in `INPUT`; chunk text, NOM/note text and tool argument values
  are still never written to it, and logs, `trace_events` and Logfire still
  never contain the query text.
- **Wiring:** `AgentTraceSink` (`src/customs_rag/observability/agent_trace.py`)
  is the `TraceSink` adapter: `record()` buffers stage events per `trace_id` (and
  forwards to the Postgres sink when `LLM_FAKE=false`); `finish()` writes the
  file. `AgentTraceMiddleware` (`src/customs_rag/api/agent_trace.py`) runs inside
  `CorrelationMiddleware`, so every call — including refusals raised before the
  scope gate and unhandled 500s — is finalized after its response. The routers
  call `mark_classification` with the outcome; the error handlers call
  `mark_error` with the error code. Controlled by `AGENT_TRACE_LOG_ENABLED`
  (default `true`); the hermetic test settings set it to `false`.
- Writing a trace never changes a response and never raises (a failed write is
  logged as `agent_trace_write_failed` and swallowed).

## Privacy: what is never logged

The query text is never logged, never placed in `trace_events` and never
exported to Logfire. Logs record `chars` and `query_hash` instead. The
never-logged list (plan §4.13) applies to structured logs, `trace_events` and
Logfire; the local agent trace log file is the one exception since spec 024
(its `INPUT` section carries `user_query` and `search_query`, for operator
review only):

- API keys, tokens, request headers;
- rendered prompts or template text;
- request and response payload text (including the query);
- full provider exception bodies (log type plus message truncated to ≤ 400
  characters).

Also logged instead of content: `chars`, `chunk_count`, `prompt_version`,
`model`, tokens, latency, `cache_hit`, counts and ids.

The chat tables store `query_text` in Postgres because the chat must replay;
that is a database record, not a log, and it is still redacted before Logfire
export.

The response cache never stores the query text in a key: the exact key is a
SHA-256 hex digest (`exact_key`), and the semantic hash carries the hex
`bucket_tag` plus the embedding (`src/customs_rag/classification/cache.py`, spec 018).

## Logfire export (spec 017)

- `configure_logfire(settings, app=None)` (`src/customs_rag/observability/logfire.py`)
  is called in `create_app`: it is a no-op (no import, returns `False`) when
  `LOGFIRE_ENABLED=false` or `LOGFIRE_TOKEN` is empty; with a token it lazily
  imports `logfire`, calls `logfire.configure(service_name=…, token=…,
  send_to_logfire="if-token-present", console=False)` and instruments FastAPI and
  httpx. Any failure is logged as `logfire_configure_failed` and swallowed.
- `LogfireTraceSink` wraps the trace sink (`get_trace_sink`): each stage event is
  forwarded to the downstream sink and emitted to Logfire as `trace_<stage>`
  with `redact_fields` — never-logged keys (`query`, `query_text`, `text`,
  `system`, `user`, `prompt`, `payload`, `response`, `headers`, `api_key`)
  dropped, every value capped at 400 characters.
- Settings: `LOGFIRE_ENABLED` (default `true`), `LOGFIRE_TOKEN` (empty → off),
  `LOGFIRE_SERVICE_NAME` (`paca`).

## Metrics (spec 022)

- `GET /v1/metrics` returns `requests`, `status_counts`, `abstention_rate`,
  `scope_gate_refusals`, `scope_gate_degraded`, `retrieval_candidate_avg`,
  `citation_coverage_avg`, `stage_latency_ms`, `cache_hits`, `cache_misses` and
  `usage` (the ledger totals).
- `compute_metrics(trace_events, request_log, usage_totals)` is pure;
  `collect_metrics(engine, usage_totals)` reads `trace_events` and `request_log`
  with SQLAlchemy and returns zero-filled metrics with a `metrics_unavailable`
  warning when a table is missing. The hermetic provider (`LLM_FAKE`) returns the
  zero-filled shape with the ledger totals. No Prometheus.

## Usage ledger (spec 022)

- `UsageLedger` (`src/customs_rag/observability/usage_ledger.py`) is a
  thread-safe in-process ledger: `record(event, model=…, tokens_in=…,
  tokens_out=…, cost_usd=…, cache_hit=…)` and `totals()` returning `calls`,
  `cache_hits`, `input_tokens`, `output_tokens`, `total_tokens`, `cost_usd`
  (6 decimals) and `by_event`.
- `ClassificationService` books `classification` per run (cache hit → zero
  tokens/cost, `cache_hit=true`); `ScopeGate` books `scope_gate` per classifier
  call. `GET /v1/usage` returns the running totals; a restart starts at zero.
  Per-request cost is already persisted on `conversation_messages.answer_json`
  and `generation` in the response.

## What exists today

- `src/customs_rag/observability/logging.py` — `configure_logging`.
- `src/customs_rag/observability/events.py` — `emit`.
- `src/customs_rag/observability/trace_sink.py` — `NoopTraceSink`,
  `FakeTraceSink`, `PostgresTraceSink`.
- `src/customs_rag/observability/agent_trace.py` — `AgentTraceSink` (file per
  call), `render_trace`, `finish_call`, `level_for_outcome`; wired by
  `AgentTraceMiddleware` in `src/customs_rag/api/agent_trace.py`.
- `src/customs_rag/observability/logfire.py` — `configure_logfire`,
  `LogfireTraceSink`, `redact_fields`, `wrap_with_logfire` (spec 017).
- `src/customs_rag/observability/usage_ledger.py` — `UsageLedger` (spec 022).
- `src/customs_rag/observability/metrics.py` — `compute_metrics`, `collect_metrics`
  (spec 022).
- `GET /v1/usage` and `GET /v1/metrics` — read-only routes in
  `src/customs_rag/api/routers/usage.py` and `metrics.py` (spec 022).
- `CorrelationMiddleware` in `src/customs_rag/api/main.py` — ids, contextvars,
  echoed headers.
- `trace_events` and `request_log` tables (migration `0003_conversations`),
  populated by `ClassificationService`; `GET /v1/trace/{trace_id}` reads them.
