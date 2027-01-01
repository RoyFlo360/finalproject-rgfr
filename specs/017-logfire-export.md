# 017 — Pydantic Logfire export (redacted) with trace events and FastAPI spans

- **Status:** Implemented
- **Date:** 2026-12-29
- **Scope:** `src/customs_rag/observability/logfire.py` (new), `src/customs_rag/shared/config.py`, `src/customs_rag/api/main.py`, `src/customs_rag/shared/dependencies.py`, `pyproject.toml`/`uv.lock` (dependency), `tests/unit/test_logfire.py` (new), `tests/unit/test_config.py`, `docs/observability.md`, `docs/operations.md`, `docs/technologies.md`, `docs/architecture.md`, `docs/decisions.md`, `rules/security.md`, `README.md`, `AGENTS.md`, `specs/README.md`
- **Supersedes / Superseded by:** — (implements the Logfire item marked PLANNED in `docs/observability.md`)

## Problem

The plan (§4.8, §4.13) specifies structlog + Pydantic Logfire: trace events and
exception spans exported with query text redacted, off when no token is
configured. Today `docs/observability.md` marks Logfire export as **PLANNED —
not yet implemented**; `trace_events` only reaches Postgres and no exception spans
leave the process.

## Goals

- A guarded `configure_logfire(settings, app=None) -> bool` helper that:
  - is a no-op (returns `False`, imports nothing) when `LOGFIRE_ENABLED=false` or
    `LOGFIRE_TOKEN` is empty;
  - lazily imports `logfire`, configures `service_name`, `token`,
    `send_to_logfire="if-token-present"`, `console=False`, instruments the FastAPI
    app (`instrument_fastapi`) and httpx (`instrument_httpx`);
  - never breaks startup: any import/config error is logged as
    `logfire_configure_failed` and swallowed.
- A `LogfireTraceSink(downstream, *, emit=None)` `TraceSink` adapter that forwards
  every stage event to its downstream sink and emits the same event to Logfire
  as `logfire.info("trace_<stage>", ...)`; it **drops** never-logged keys
  (`query`, `query_text`, `text`, `system`, `user`, `prompt`, `payload`,
  `response`, `headers`, `api_key`) and truncates string values to 400 chars.
- `get_trace_sink()` wraps the built sink with `LogfireTraceSink` only when
  Logfire is configured (token present); tests and token-less runs keep the exact
  existing sink types.
- New settings: `LOGFIRE_ENABLED: bool = True`, `LOGFIRE_TOKEN: str | None = None`,
  `LOGFIRE_SERVICE_NAME: str = "paca"`.

## Non-goals

- No Sentry, Langfuse, OpenTelemetry SDK wiring beyond what the `logfire` package
  brings, no Prometheus.
- No change to the `trace_events` schema or the agent trace log files.
- No real Logfire token in the repository or CI; hermetic tests use a fake module.

## Design

- `observability/logfire.py`:
  - `_STATE = {"configured": False}`; `configure_logfire` sets it true only after
    `logfire.configure` succeeded.
  - `redact_fields(data: dict) -> dict`: drops denylisted keys and caps values at
    400 characters; nested dicts/lists are stringified safely.
  - `logfire_message(stage: str, data: dict) -> None`: no-op unless configured;
    otherwise `logfire.info(f"trace_{stage}", **redact_fields(data))`.
  - `LogfireTraceSink`: `record` forwards to downstream (errors swallowed), then
    calls `emit(stage, data)`; `emit` defaults to `logfire_message`.
  - `wrap_with_logfire(sink, settings) -> TraceSink`: returns `sink` unchanged
    unless `settings.LOGFIRE_ENABLED and settings.LOGFIRE_TOKEN`; otherwise
    returns `LogfireTraceSink(sink)`.
- `api/main.py`: call `configure_logfire(settings, app=app)` in `create_app`
  after building the `FastAPI` object (guarded; token-less is a no-op).
- `shared/dependencies.py::get_trace_sink`: calls `wrap_with_logfire` on the
  built sink; the singleton cache key stays keyed by settings id.
- Dependency: `logfire[fastapi,httpx]>=6.0.1` added to `pyproject.toml`
  dependencies and `uv.lock` (`docs/technologies.md` row).
- Alternative rejected: calling `logfire.configure` with
  `send_to_logfire="if-token-present"` and no token guard — it would initialise
  the SDK and attempt exports in tests; the explicit token/enabled guard keeps
  hermetic runs silent.

## Contract

```text
LOGFIRE_ENABLED=true, LOGFIRE_TOKEN set   → configure_logfire returns True,
                                             instrument_fastapi called, trace events exported
LOGFIRE_ENABLED=true, LOGFIRE_TOKEN empty → configure_logfire returns False, no import/call
LOGFIRE_ENABLED=false, token set          → configure_logfire returns False

GET /v1/health → unchanged
trace event data → Logfire receives only sanitized fields (query text never)
```

## Tests

- Unit (`tests/unit/test_logfire.py`, fake `logfire` module injected through
  `sys.modules`): no token → no import, returns False; token → configure call
  arguments, `instrument_fastapi`/`instrument_httpx`; import/config exception
  returns False and logs; `redact_fields` removes every denylisted key, caps
  strings, handles nested values; `LogfireTraceSink` forwards to downstream and
  emits redacted event; `wrap_with_logfire` returns the same sink when disabled or
  token-less.
- Unit (`tests/unit/test_config.py`): defaults for the three settings and
  `LOGFIRE_TOKEN` env override.
- Integration (`tests/unit/test_logfire.py`): `create_app(build_settings())`
  without token does not configure Logfire; with token and fake module, config is
  called once.
- Security: query text never appears in the fake Logfire payload (assert on the
  exported fields of a classification trace event).
- Docs/CI: no new workflow job; `docs/technologies.md` dependency row.

## Verification

Verified 2026-12-29 (Windows, uv, Python 3.14):

- `uv run pytest -q tests/unit/test_logfire.py tests/unit/test_config.py` → all metadata tests green
  (test_logfire.py: 10 tests; test_config.py green).
- `uv run pytest -q` → **765 passed, 9 skipped** (full hermetic suite after specs 016–022).
- `uv run pytest -q tests/test_docs_links.py` → 33 passed.
- `uv run ruff check --no-cache .` → All checks passed!

Not verified: a real Logfire project export (needs a live token/network; not
available in the hermetic suite); the tests inject a fake `logfire` module via
`sys.modules`.

## Follow-ups

- Optional: configure a real `LOGFIRE_TOKEN` in a deployment and verify spans in
  the Logfire UI; add an exception-span note to the runbook.
  (No exception span call was added in this change: `configure_logfire`
  instruments FastAPI and httpx; the existing error handler logs to structlog.)
