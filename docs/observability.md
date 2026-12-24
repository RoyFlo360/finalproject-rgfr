# Observability

Structured logs, per-request trace events, error capture and metrics. The
stack is the same as the legacy project: **structlog + Pydantic Logfire**, no
dedicated error-tracking vendor. Implemented: the structlog configuration
(`src/customs_rag/observability/logging.py`), the correlation middleware that
binds `request_id` and `trace_id` to the structlog contextvars, `events.emit`
(`src/customs_rag/observability/events.py`), the `TraceSink` adapters
(`src/customs_rag/observability/trace_sink.py`: `NoopTraceSink`,
`FakeTraceSink`, `PostgresTraceSink`) and the `trace_events` table written by
`POST /v1/classify` (migration `0003_conversations`). Logfire export, the
metrics and the usage ledger are PLANNED — not yet implemented.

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
  vendor; Logfire receives the exception span and the event.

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
| `reformulate` | model, prompt_version, variant count, source (`llm` or `fallback`), chars, query_hash |
| `retrieve` | variant count, candidate count, latency_ms, used_rate_filter |
| `rerank` | enabled, top_k, latency_ms, model |
| `generate` | model, fallback_used, prompt_version, tokens_in, tokens_out, cost_usd, latency_ms |
| `guard` | citation_coverage, unsupported_claims_removed, output (`pass` or `repaired`) |

The same stage names appear in `trace.stages_ms` of the response; `trace_id`
and `request_id` link the response, the rows and the logs. `GET /v1/trace/{trace_id}`
returns the rows ordered by time (404 when unknown). It reads `trace_events`
directly, so a refused request (422, no `request_log` row) is still traceable.

### Ingest stages

Ingest emits its own stage events (`extract`, `clean`, `normalize`, `validate`,
`reconcile`, `chunk`, `embed`, `index`) stored on the `ingest_runs` row
(`stages` JSONB), not in `trace_events`.

## Privacy: what is never logged

The query text is never logged, never placed in `trace_events` and never
exported to Logfire. Logs record `chars` and `query_hash` instead. The
never-logged list (plan §4.13):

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

## Logfire export (PLANNED — not yet implemented)

- Pydantic Logfire receives trace events and exception spans.
- Query text is redacted before export: only hashes, counts and shapes leave
  the process.
- Logfire export is off when no token is configured.

## Metrics (PLANNED — not yet implemented)

Computed from `trace_events`, `ingest_runs` and evals; no Prometheus:

- latency per stage and total;
- retrieval hit rate and candidate counts;
- abstention rate and `no_evidence` rate;
- citation coverage and unsupported claims removed;
- scope-gate refusal counts and classifier fallback counts;
- token and cost totals per request from the usage ledger;
- off-topic refusal precision and false-positive rate from the evals.

## Usage ledger (PLANNED — not yet implemented)

Per request: `tokens_in`, `tokens_out`, `cache_hit`, `model`, `cost_usd`
(prices from settings, rounded to 6 decimals), echoed in the response
`generation` block and stored with the message answer. The scope-gate call is
booked under event `scope_gate`. The `generation` cost fields are already stored
on messages; a separate ledger table is not implemented.

## What exists today

- `src/customs_rag/observability/logging.py` — `configure_logging`.
- `src/customs_rag/observability/events.py` — `emit`.
- `src/customs_rag/observability/trace_sink.py` — `NoopTraceSink`,
  `FakeTraceSink`, `PostgresTraceSink`.
- `CorrelationMiddleware` in `src/customs_rag/api/main.py` — ids, contextvars,
  echoed headers.
- `trace_events` and `request_log` tables (migration `0003_conversations`),
  populated by `ClassificationService`; `GET /v1/trace/{trace_id}` reads them.
- PLANNED — not yet implemented: Logfire integration, the metrics.
