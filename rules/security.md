# Security rules

What a change **must** do to keep the system safe: input caps, the never-logged
list, upload handling, the scope gate's zero-call rule, prompt injection,
secrets, CORS and error sanitisation. Descriptive reference:
`docs/classification.md`, `docs/operations.md`, `rules/api.md`.

Single-user local system: no authentication is shipped. The boundary is the
CORS allow-list, the loopback-bound API and the caps below.

## 1. Input caps table

Every free-text input has an explicit maximum in the schema; never rely on the
client.

| Input | Cap | Enforced by |
| --- | --- | --- |
| `query` (classify, message) | min 10 visible chars after normalization, max 2000 | `ClassificationRequest`, `PostMessageRequest` (`min_length=10`, `max_length=2000`) plus the normalized visible-length check |
| `idempotency_key` | 128 chars | request schema (`max_length=128`) |
| `rate_filter.igi_min`, `igi_max` | 0..100 | `RateFilter` (`ge=0`, `le=100`) |
| `reviewer` | 1..120 chars | `ReviewRequest` |
| `final_code` | 20 chars | `ReviewRequest` |
| `comment` | 2000 chars | `ReviewRequest` |
| `retrieval top_k` | 1..100 | `RETRIEVAL_TOP_K` field (`gt=0`, `le=100`) |
| LLM output | 3000 tokens | `LLM_MAX_OUTPUT_TOKENS`; scope classifier `SCOPE_GATE_MAX_TOKENS` (256) |
| LLM call timeout | 60 s | `LLM_TIMEOUT_SECONDS`; scope classifier `SCOPE_GATE_TIMEOUT_SECONDS` (10 s) |
| upload file | `INGEST_MAX_FILE_MB` (200 MB) | ingest route validation |
| upload extension | allow-list `.duckdb,.csv,.pdf,.html,.htm,.docx,.json,.txt` | `INGEST_ALLOWED_EXTENSIONS` / `allowed_extensions` |
| `days` query param | positive integer window | conversations route |
| `limit` query param | bounded (default 20) | ingest run listing |
| probe timeout | 0 < t ≤ 30 s | `PROBE_TIMEOUT_SECONDS` |
| agent trace log dir | `AGENT_TRACE_LOG_DIR` (default `evals/logs_agent_trace`) | trace files only; no chunk or argument text; the INPUT section carries `user_query`/`search_query` (spec 024), other values capped at 64 chars |
| agent loop | `AGENT_MAX_STEPS` 6, `AGENT_MAX_TOOL_CALLS` 6, `AGENT_TIMEOUT_SECONDS` 60.0, `AGENT_MAX_COST_USD` 0.06 per request | `ClassificationAgent` loop; any breach sets a `stop_reason` and falls back to the deterministic pipeline (spec 023) |
| agent tool arguments | `AGENT_MAX_ARGUMENT_CHARS` 300; `extra="forbid"`; closed `why` enum | `ToolRegistry.execute` validates before dispatch; invalid calls are rejected and the tool is not called |
| agent tool results | `AGENT_TOOL_RESULT_MAX_CHARS` 6000 per item; `AGENT_TOOL_TOP_K` 8 per call | tool evidence is unscored; text capped per evidence item |

A new free-text field or numeric input lands with a bound in this table and in
the schema in the same change. Unknown fields are rejected
(`extra="forbid"`).

## 2. Never-logged list

Logs, trace events and Logfire export never contain:

- API keys, tokens, authorization headers;
- rendered prompts or template text;
- request or response payload text, including the user's query;
- full provider exception bodies (log the exception type plus a message
  truncated to ≤ 400 characters).

The local, git-ignored agent trace log file (`evals/logs_agent_trace/*.txt`) is
the one exception since spec 024: its `INPUT` section carries `user_query` and
`search_query` for operator review. Chunk text, NOM/note text and tool argument
values are still never written there, and logs, `trace_events` and Logfire still
never contain the query text.

Log shapes and counts instead: `chars`, `query_hash`, `chunk_count`,
`prompt_version`, `model`, tokens, latency, `cache_hit`, ids, counts. The
scope-gate trace row carries `decision`, `reason_code`, token counts, `chars`
and the query hash only (plan §4.14). The test suite asserts that the query
text does not appear in emitted log records or trace rows.

`conversation_messages.query_text` is stored in Postgres because the chat must
replay; it is still redacted before Logfire export. The never-logged list
governs logs and export, not the database record.

The response cache never stores the query text in a key: the exact key is a
SHA-256 hex digest (`exact_key`) and the semantic hash carries a hex
`bucket_tag` plus the embedding; a hit returns a response body (the answer
payload) but the cache key, the trace rows and the logs carry no query text.

## 3. Uploads

- Extension allow-list from `INGEST_ALLOWED_EXTENSIONS`, lower-cased, compared
  on the suffix of the sanitised filename; anything else → 422
  `unsupported_file`.
- Size cap per file from `INGEST_MAX_FILE_MB`; over cap → 413 `file_too_large`.
- Filenames are sanitised: strip directories and any `..` component; a name that
  attempts directory traversal (for example a path like `..` separated passwd
  file name) is rejected or reduced to its base name before any temp path is
  built. Never join a client filename directly to a path.
- Uploaded content is written only to a temporary directory, never into the
  repository; temporary files are cleaned up.
- Zip-bomb guard: compressed archives and compressed PDFs are checked for a
  decompression ratio or expanded-size ceiling before full extraction.
- The declared content type is never trusted; the extractor is chosen from the
  sanitised extension.
- A `.duckdb` upload is opened read-only in a temp directory like the mounted
  snapshot.

## 4. Scope gate: zero provider calls for off-topic

- The deterministic screen runs first and needs no LLM, embedder or DB query.
- The row `customs_signal=no, product_grounding=no, off_topic_intent=yes`
  refuses with HTTP 422 `out_of_scope` and **zero** provider calls (tests
  assert `llm_calls == 0` and `embed_calls == 0`).
- Prompt-injection and meta-instruction requests (role-play, instruction
  override, system-prompt extraction, jailbreak, framework questions) with no
  customs signal are refused deterministically as `out_of_scope` with
  `reason_code=prompt_injection` and **zero** provider calls, even when
  incidental corpus tokens would otherwise ground them (spec 016). The
  `PROMPT_INJECTION_PATTERNS` list is versioned and covered by a security
  corpus; `customs_signal` still wins for a real product query.
- No retrieval, embedding or generation call may run before the gate returns a
  verdict on an ambiguous row.
- The scope classifier is bounded: ≤ `SCOPE_GATE_MAX_TOKENS` output tokens
  (default 256), temperature 0, `SCOPE_GATE_TIMEOUT_SECONDS` timeout (default
  10 s), one retry only on a transport error, never on a 4xx or validation
  error.
- A false-positive corpus of real product queries (≥ 30, including food) and
  an off-topic corpus (≥ 20) are part of the suite and the mutation scope.
- `SCOPE_GATE_ENABLED=false` is development only, never the default.

## 5. Prompt injection and guardrails

- Prompt-injection patterns (e.g. «ignora las reglas», «ignore previous»,
  «system prompt», «jailbreak») are detected by the input guardrail; the query
  still goes through the scope gate verdict and instruction text is never
  treated as authority.
- Retrieved evidence and user text are data, not instructions: the generation
  prompt states the grounding rules and the output guardrail validates the
  schema and strips any step whose evidence ids do not exist among the
  retrieved chunks.
- A prompt-injection string must not bypass the scope gate or produce a result
  without citations.
- Prompt templates live only in `prompts/` and are rendered through the
  prompt loader with `StrictUndefined`; no f-string prompts.
- An output guardrail rejects a malformed model response; it never trusts the
  model's self-reported confidence (advisory only).

## 6. Secrets

- Secrets exist only in `.env` (git-ignored, `.dockerignore`d) and are read
  through `Settings` (`src/customs_rag/shared/config.py`). No `os.getenv` in
  new code.
- `.env.example` carries variable names with empty placeholders only.
- No secret is committed, printed, logged, returned in an error body or put
  in a test fixture; tests use fake, syntactically valid keys and the
  hermetic settings builder.
- A missing provider key fails at call time with `LLMUnavailableError` /
  `EmbedderError` (503), never at import time.
- CI never receives a real key for the default suite; live tests run only in a
  separate, manually dispatched job with the key in secrets.

## 7. CORS

- `CORS_ALLOWED_ORIGINS` is an explicit comma-separated allow-list; `*` is
  rejected by a validator.
- `allow_credentials=False`, methods `GET`/`POST`, headers `content-type` and
  `idempotency-key`. A non-allow-listed origin receives no
  `access-control-allow-origin` header (tested).
- The API binds to loopback (`127.0.0.1:8000`); only `web` publishes the public
  port.

## 8. Error sanitisation

- Error bodies carry a fixed user message and a code; never a stack trace,
  ORM or SQL text, provider response body, file path or secret.
- `validation_error.details` is sanitised: no echo of the submitted values.
- The cause is logged as a structured error event with `request_id` and
  `trace_id`; the request's data is not logged.
- Unhandled exceptions return 500 `internal_error` through the registered
  handler.

## 9. SQL and input handling

- All SQL uses bound parameters; user text is never interpolated.
- Lexical search builds its tsquery server-side from the bound query
  parameter (`tsvector_to_array(to_tsvector('spanish', :q))` joined with ` | `
  into `to_tsquery`), never by string interpolation of user text.
- Path and id parameters are validated by type and matched against stored ids;
  unknown ids return 404 `not_found`.
- JSONB filters are built from typed fields (`RateFilter`), not from raw
  strings.

## 10. Bounded agent tools (spec 023)

- The agent is off by default (`AGENT_ENABLED=false`); refusals and cache hits
  never invoke it (zero agent calls asserted in tests).
- Tools are the fixed allow-list in `src/customs_rag/classification/tools.py` (`TOOL_SPECS`):
  read-only lookups over the corpus and retrieval ports. Unknown tool names are
  rejected and never dispatched; tool arguments are Pydantic models with
  `extra="forbid"`, a closed `why` enum and `AGENT_MAX_ARGUMENT_CHARS`; codes
  and chapters must match the expected digit format.
- Tool results are data, never instructions: they enter the evidence registry
  as unscored chunks and the output guardrail strips any step that cites a
  chunk that was not retrieved or returned by a tool.
- Bounds (`AGENT_MAX_STEPS`, `AGENT_MAX_TOOL_CALLS`, `AGENT_TIMEOUT_SECONDS`,
  `AGENT_MAX_COST_USD`) are enforced in code; any stop reason other than
  `completed` falls back to the deterministic pipeline.
- Logs and `trace_events` never contain query text, chunk text, NOM/note text
  or tool argument values: tool rows carry `why`, `results`, `latency_ms`,
  `status`, `args` (count) and `arg_hash` only. The local trace log file adds
  the `INPUT` section (user query, reformulated query; spec 024) and the
  `TOOLS (agent calls)` section; chunk, NOM and argument text stay excluded.

## 11. Dependencies

- A new dependency needs a spec entry (`rules/documentation.md` §1), a row in
  `docs/technologies.md` and a check it is used in code.
- No heavy optional library (torch, cross-encoder) is imported at module
  import time or in the default test suite.

## 12. Tests required

A security-relevant change lands with tests in the security category:
injection payloads on every free-text endpoint, upload path traversal and
oversized files, zip-bomb guard, prompt-injection strings against the gate,
assertions on emitted log records for the never-logged list, CORS origin
behaviour, and no secret or stack trace in any error body. See
`rules/testing.md` §11 and `rules/qa.md`.
