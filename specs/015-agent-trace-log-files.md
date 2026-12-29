# 015 — Agent trace log files: one `<level>-<timestamp>.txt` per classification call

- **Status:** Implemented
- **Date:** 2026-12-29
- **Scope:** `src/customs_rag/observability/agent_trace.py` (new), `src/customs_rag/api/agent_trace.py` (new), `src/customs_rag/api/main.py`, `src/customs_rag/api/errors.py`, `src/customs_rag/api/routers/classify.py`, `src/customs_rag/api/routers/conversations.py`, `src/customs_rag/classification/repository.py`, `src/customs_rag/shared/config.py`, `src/customs_rag/shared/dependencies.py`, `scripts/e2e_no_llm.py`, `docker-compose.yml`, `.env.example`, `.gitignore`, `evals/logs_agent_trace/` (new), `tests/unit/test_agent_trace.py` (new), `tests/conftest.py`, `docs/observability.md`, `docs/operations.md`, `docs/decisions.md`, `specs/README.md`, `README.md`, `AGENTS.md`, `rules/qa.md`, `rules/security.md`, `docs/glossary.md`, `docs/architecture.md`, `plan.md`
- **Supersedes / Superseded by:** — (extends the `TraceSink` wiring; no API change)

## Problem

Every classification call writes `trace_events` rows in Postgres, but there is no
per-call trace **file** on disk. The user asked for a log trace of every call
made by the system in `evals/logs_agent_trace/`, in the sectioned style of
`evals/example_run_completition.txt`, with a real timestamp, and with the log
level in the file name (`error-<timestamp>`, `warning-<timestamp>`).

## Goals

- After every call to the system (`POST /v1/classify` and
  `POST /v1/conversations/{id}/messages`) one plain-text trace file exists under
  `evals/logs_agent_trace/` (configurable with `AGENT_TRACE_LOG_DIR`).
- The file name starts with the log level and carries the UTC timestamp of the
  call finish: `info-YYYYMMDD-HHMMSS-mmm.txt`,
  `warning-YYYYMMDD-HHMMSS-mmm.txt`, `error-YYYYMMDD-HHMMSS-mmm.txt`
  (a `-2`, `-3`… suffix resolves same-millisecond collisions).
- The file content follows the `evals/example_run_completition.txt` layout:
  `SESSION` (route, request_id, trace_id, timestamps, outcome), `AUDIT TRAIL`
  (one timestamped line per system call: stage, keys, values), `RESULT` (status,
  code, confidence, band, counts, model, latency) and `ISSUES` (abstention
  note, missing evidence, refusal/failure).
- The never-logged rule holds: the query text is not in the file.
- Writing a trace file never breaks a request and never changes the response.

## Non-goals

- No change to the API schema, status codes, prompts, data or the Postgres
  `trace_events` sink (it is still written when `LLM_FAKE=false`).
- No new endpoint to read the files; they are operator artifacts on disk.
- No rotation/cleanup job: files accumulate under the ignored folder.

## Design

- `src/customs_rag/observability/agent_trace.py` — `AgentTraceSink`, a
  `TraceSink` adapter: `record()` buffers each stage event with its wall-clock
  timestamp per `trace_id` (and forwards to an optional downstream sink such as
  `PostgresTraceSink`); `finish()` pops the buffer, picks the level and writes
  one new file with `open("x")` (atomic collision handling: `-2`, `-3`…).
  `render_trace()` is the pure text renderer; `finish_call()` is the
  best-effort helper used by the HTTP layer (sinks without `finish` — `Noop`,
  `Fake`, `Postgres` — are ignored). Stage/result values are capped (64 chars) so a
  payload cannot flood a line; `ISSUES` lines are printed in full.
- Level mapping (`level_for_outcome`): `answered` → `info`; `abstained`,
  `no_evidence`, `query_too_short`, `out_of_scope`, `validation_error` →
  `warning`; `llm_unavailable`, `dependency_unavailable`, `internal_error`,
  any 5xx → `error`; any other 4xx → `warning`.
- `src/customs_rag/api/agent_trace.py` — `AgentTraceMiddleware` added **inside**
  `CorrelationMiddleware` so `request_id` / `trace_id` exist when the call
  finishes. Routers call `mark_classification(request, answer)` with the outcome
  and result summary; `api/errors.py` handlers call `mark_error(request, code)`
  (query too short, out of scope, validation, 404, 503, 500). The middleware
  resolves `get_trace_sink` through the app overrides (tests can swap a fake) and
  calls `finish_call` after the response; non-classification routes write
  nothing.
- Wiring: `Settings.AGENT_TRACE_LOG_ENABLED` (default `true`) and
  `Settings.AGENT_TRACE_LOG_DIR` (default `evals/logs_agent_trace`, relative to
  the repo root via the `agent_trace_log_dir` property);
  `build_trace_sink(engine, fake=..., settings=...)` wraps the backend in
  `AgentTraceSink` when enabled. The hermetic `build_settings()` sets
  `AGENT_TRACE_LOG_ENABLED=False` so tests never write into the repo folder.
- Compose: `api` gets `AGENT_TRACE_LOG_DIR=/srv/agent-traces` and mounts
  `./evals/logs_agent_trace:/srv/agent-traces` so container calls land in the
  repo folder. `.gitignore` ignores `evals/logs_agent_trace/*.txt` and the
  folder keeps a `.gitkeep`.
- Rejected alternative: only writing the file from the service's own `_trace`
  helper — it could not see refusals raised before/inside the pipeline
  (`QueryTooShortError`, `OutOfScopeError`, LLM outage, 500), which need a
  `warning`/`error` trace too; the middleware finalizes every path.

## Contract

```text
POST /v1/classify
  answered           → evals/logs_agent_trace/info-YYYYMMDD-HHMMSS-mmm.txt
  abstained/no_ev.   → evals/logs_agent_trace/warning-YYYYMMDD-HHMMSS-mmm.txt
  out_of_scope 422   → warning-…  (ISSUES: out_of_scope (HTTP 422))
  validation_error   → warning-…
POST /v1/conversations/{id}/messages → same per call, route shown in SESSION
LLM/dependency 503   → error-…   (ISSUES or outcome line)
unhandled 500        → error-…
GET /v1/health, POST /v1/conversations, … → no file
```

File content (sections): `SESSION`, `AUDIT TRAIL (system calls)`, `RESULT`,
`ISSUES` — matches `evals/example_run_completition.txt` in structure.

## Tests

- Unit: `tests/unit/test_agent_trace.py` — level mapping table, file naming
  (`info-…`, `warning-…`, `error-…`, same-millisecond collision), report
  sections, event order and values, clock timestamps, downstream forwarding,
  unwritable directory swallowed, `finish_call` on sinks without `finish`,
  Settings defaults/property, `build_trace_sink` wrapping with/without settings.
- Integration through the HTTP app: answered → one `info-…` file with stages
  and result; abstained → `warning-…` with threshold issue; off-topic 422 →
  `warning-…` without `RESULT`; short query → `warning-…`; LLM outage 503 →
  `error-…`; unhandled 500 → `error-…` without exception text; conversation
  message route writes its own file; non-classification routes write nothing.
- Security: never-logged — query text absent from the file (`query_hash` present).
- Pins: compose mount + env example keys.

## Verification

Run 2026-12-29 on Windows, Python 3.14.3:

- `uv run pytest -q tests/unit/test_agent_trace.py` → **23 passed**.
- `uv run pytest -q` → **573 passed, 8 skipped** (baseline was 550).
- `uv run ruff check --no-cache .` → All checks passed!
- `uv run pytest -q tests/test_docs_links.py` → 33 passed.
- `uv run pytest -q -m smoke` → 8 passed.
- `uv run pytest -q tests/test_docker_setup.py` → 15 passed.
- `docker compose config --quiet` → exit 0.
- Manual probe (`TestClient` + `AgentTraceSink(tmp)`): answered call wrote
  `info-20261229-190030-850.txt` (SESSION, 5 stage lines with
  `HH:MM:SS.mmm` timestamps, RESULT `0402.10.01`, confidence 0.93);
  off-topic call wrote `warning-20261229-190030-864.txt` with
  `outcome: out_of_scope (HTTP 422)` and an `ISSUES` block.

Not verified: a live `docker compose up` rebuild with the new mount (compose
config validated only); a live-LLM call (fake LLM used in all checks).

## Follow-ups

- Optional retention/rotation for `evals/logs_agent_trace/` if it grows.
- Logfire export stays PLANNED.
