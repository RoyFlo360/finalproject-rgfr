# 022 — Usage ledger and metrics endpoint

- **Status:** Implemented
- **Date:** 2026-12-29
- **Scope:** `src/customs_rag/observability/usage_ledger.py` (new), `src/customs_rag/observability/metrics.py` (new), `src/customs_rag/api/routers/usage.py` (new), `src/customs_rag/api/routers/metrics.py` (new), `src/customs_rag/api/main.py`, `src/customs_rag/shared/dependencies.py`, `src/customs_rag/classification/service.py`, `src/customs_rag/classification/scope_gate.py` (ledger record only), `tests/unit/test_usage_ledger.py` (new), `tests/unit/test_metrics.py` (new), `tests/integration/test_usage_metrics_api.py` (new), `docs/observability.md`, `docs/architecture.md`, `docs/data-flows.md`, `docs/operations.md`, `docs/decisions.md`, `rules/api.md`, `rules/qa.md`, `README.md`, `AGENTS.md`, `specs/README.md`
- **Supersedes / Superseded by:** — (implements the usage ledger and metrics items marked PLANNED in `docs/observability.md`)

## Problem

`docs/observability.md` marks the usage ledger and metrics as **PLANNED**:
no running token/cost totals exist, the scope-gate call is not booked, and no
aggregate metrics are exposed. `GenerationInfo` already carries per-request
tokens and cost, and `trace_events` / `ingest_runs` hold the raw stage data.

## Goals

- `observability/usage_ledger.py`: thread-safe `UsageLedger` with
  `record(event, *, model="", tokens_in=0, tokens_out=0, cost_usd=0.0,
  cache_hit=False)` and `totals() -> dict`:
  `{calls, cache_hits, input_tokens, output_tokens, total_tokens, cost_usd,
  by_event: {event: {calls, cache_hits, input_tokens, output_tokens,
  total_tokens, cost_usd}}}` (costs rounded to 6 decimals).
- `ClassificationService` records:
  - `scope_gate` when the tiny classifier call returns (tokens/cost/model from
    `LLMResult`);
  - `classification` for each pipeline run (generation result; `cache_hit=true`
    with zero tokens/cost on a cache hit).
  The ledger is an optional constructor keyword (`usage_ledger=None`), so
  existing hermetic tests are unchanged.
- `GET /v1/usage` returns `UsageTotalsResponse` (`calls`, `cache_hits`,
  `input_tokens`, `output_tokens`, `total_tokens`, `cost_usd`, `by_event`).
- `observability/metrics.py`:
  - `compute_metrics(trace_events, request_log, usage_totals) -> dict` pure
    aggregation: `requests`, `status_counts`, `abstention_rate`,
    `scope_gate_refusals`, `scope_gate_degraded`, `retrieval_candidate_avg`,
    `citation_coverage_avg`, `stage_latency_ms` (average per stage when the
    event data carries `latency_ms`), `cache_hits`, `cache_misses`,
    `usage` (ledger totals).
  - `collect_metrics(engine, usage_totals) -> dict` reads `trace_events` and
    `request_log` with SQLAlchemy `text()` (works on SQLite and Postgres),
    tolerant of missing/old tables (returns zeros + warning).
- `GET /v1/metrics` returns `MetricsResponse` with those fields, computed by
  the injected provider `get_metrics_provider` (a callable, overridden in tests).
- `get_usage_ledger` / `get_metrics_provider` factories in
  `shared/dependencies.py` (process singletons).

## Non-goals

- No Prometheus, no OpenTelemetry metrics, no new database table.
- No evals-derived off-topic precision metric in this spec (stays in evals).
- No change to `/v1/classify` response fields (tokens/cost already in
  `generation`).

## Design

- Ledger is in-process (like legacy `UsageLedger`); a restart starts at zero.
  The `by_event` split books `scope_gate` separately from `classification`.
- `ScopeGate` gains an optional `usage_ledger=None` keyword; after a successful
  classifier call it records `scope_gate` with the `LLMResult` fields and
  `cache_hit=False` (classifier cache hits record zero-cost calls? No call is
  made on cache hits, so nothing is booked).
- `ClassificationService` accepts `usage_ledger=None`; passes it to `ScopeGate`;
  records `classification` after `generate` (and `cache_hit=True` on response
  cache hits).
- Routers `usage.py` and `metrics.py` use `resolve(get_usage_ledger)` /
  `resolve(get_metrics_provider)`; `api/main.py` includes both routers.
- Metrics router schema is local to the router; no existing response model
  changes. `docs/contract/ui-consumed-routes.json` is not changed (UI does not
  call these routes); `tests/contract/test_openapi_routes.py` adds the two
  routes to `DOCUMENTED_ROUTES`.
- Alternative rejected: persist usage in a new table — plan says in-process
  ledger like legacy; the messages/trace rows already persist per-request cost.

## Contract

```text
GET /v1/usage
→ 200 {"calls": 3, "cache_hits": 0, "input_tokens": 1200, "output_tokens": 300,
       "total_tokens": 1500, "cost_usd": 0.0003,
       "by_event": {"classification": {...}, "scope_gate": {...}}}

GET /v1/metrics
→ 200 {"requests": 10, "status_counts": {"answered": 6, "abstained": 3,
       "no_evidence": 1}, "abstention_rate": 0.4, "scope_gate_refusals": 2,
       "scope_gate_degraded": 0, "retrieval_candidate_avg": 5.2,
       "citation_coverage_avg": 0.95,
       "stage_latency_ms": {"retrieve": 12.0, "generate": 900.0},
       "cache_hits": 1, "cache_misses": 9, "usage": {...totals...}}
```

Both routes are read-only, touch no LLM/embedder, and return zeros on an empty
store (200, not 404).

## Tests

- Unit (`tests/unit/test_usage_ledger.py`): empty totals; record/aggregation per
  event; thread safety loop; rounding; cache hit counting; `scope_gate` split.
- Unit (`tests/unit/test_metrics.py`): pure compute on fabricated events and
  request rows; empty input; missing keys; malformed JSON tolerated;
  `collect_metrics` on SQLite (or failure tolerant).
- Integration (`tests/integration/test_usage_metrics_api.py`): `/v1/usage`
  shape with overridden ledger; `/v1/metrics` shape with overridden provider;
  classification call books `scope_gate` and `classification`; cache-hit booking
  with `FakeResponseCache` if available (else unit).
- Contract: `test_openapi_routes.py` lists both routes; response models
  declared; `/v1/usage` and `/v1/metrics` in `rules/api.md` route table.
- Security: no query text in ledger, metrics or responses; no provider call.

## Verification

Verified 2026-12-29 (Windows, uv, Python 3.14):

- `uv run pytest -q tests/unit/test_usage_ledger.py tests/unit/test_metrics.py tests/integration/test_usage_metrics_api.py`
  → 10 unit (6 ledger + 4 metrics) + 6 integration passed.
- `uv run pytest -q` → **765 passed, 9 skipped**.
- `uv run ruff check --no-cache .` → All checks passed!
- `uv run python scripts/check_contract.py` → OK: all 11 UI-consumed routes are declared in the OpenAPI schema.
- `/v1/usage` and `/v1/metrics` are declared in `tests/contract/test_openapi_routes.py`.

Not verified: live traffic aggregate accuracy over a long Postgres run; the
metrics provider is zero-filled under `LLM_FAKE` and the SQL aggregation path
(`collect_metrics`) is exercised only against an in-memory SQLite engine in the
unit tests.

## Follow-ups

- Optional persistence of ledger totals in Redis/Postgres if restart-durable
  totals are needed.
