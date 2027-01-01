# 023 — Bounded, feature-flagged classification agent with read-only tools

- **Status:** Implemented
- **Date:** 2026-12-30
- **Accepted:** 2026-12-30 (reviewer confirmed all open questions)
- **Implemented:** 2027-01-01
- **Scope:** `src/customs_rag/classification/` (`agent.py` or similar, `tools.py`, `ports.py`, `schemas.py`, `service.py`), `prompts/agent/v1/`, `src/customs_rag/shared/config.py`, `.env.example`, `README.md`, `docs/operations.md`, `docs/classification.md`, `docs/data-flows.md`, `docs/observability.md`, `docs/technologies.md`, `rules/security.md`, `tests/unit/`, `tests/integration/`, `tests/security/`, `tests/maintainability/`
- **Supersedes / Superseded by:** — (additive; the deterministic pipeline of specs 004/016/018 stays the default path)

## Problem

The classification pipeline is a fixed, single-shot sequence inside
`ClassificationService.classify` (`src/customs_rag/classification/service.py`,
documented in `README.md` "Pipeline (classification request)" and
`docs/data-flows.md`):

```text
normalize -> scope gate -> cache -> reformulation LLM -> hybrid retrieval -> RRF
-> rerank -> no_evidence check -> generation LLM -> guardrails -> confidence
-> threshold -> response
```

`LLMClient` (`src/customs_rag/classification/ports.py`) exposes one method,
`call_structured(system, user, schema, schema_name, max_tokens, temperature,
timeout)`, and `LiteLLMClient` calls LiteLLM with `messages` +
`response_format: json_schema`. There is no `tools`, `tool_choice` or
multi-step loop anywhere in `src/customs_rag/`, and `pyproject.toml` declares
no agent framework.

That fixed sequence has concrete limits on the current corpus:

- **Missing facets are recorded but never acted on.** The reformulation prompt
  fills `extracted.missing_facets` (material, use, origin, …), and the
  response echoes them, but the system cannot ask a targeted follow-up or
  look up a facet by code; it just retrieves on the rewritten query.
- **Exact lookups are reachable only by ranking.** Rates, NOM requirements,
  national notes and the ancestor chain for a specific code exist as chunk
  metadata and chunks, but the model cannot request "give me the rates for
  `0402.10.01`" or "the national notes for chapter 04"; it only sees whatever
  the top-k of hybrid retrieval returned for the rewritten query. A code it
  wants to compare may not be in that top-k.
- **The model cannot choose between lookup strategies.** Vector, lexical and
  rate-filter paths are chosen deterministically from the query text
  (`has_rate_intent`, `rate_filter`), not by the evidence the model has seen.

None of these needs an autonomous agent to fix; they need at most a small,
bounded set of read-only lookups the model may request before the final
grounded answer. This spec defines that capability, off by default, without
changing the default path or the response contract.

## Goals

- Add an optional agentic path behind a setting, **default off**
  (`AGENT_ENABLED=false`), for in-scope classification requests only.
- Give the model a small **allow-list of read-only tools** over the existing
  corpus contracts, each returning structured evidence with provenance
  (`chunk_id`, code, level, description, rates, source fields):
  - `search_corpus(query)` — hybrid retrieval over the active snapshot;
  - `get_chunk(chunk_id)` — read one chunk with its metadata;
  - `get_hierarchy_path(code)` — ancestor chain of a code;
  - `get_rates(code)` — IGI/IGE metadata for a code (never computed);
  - `get_nom_requirements(code)` — NOM requirement chunks for a code;
  - `get_national_notes(chapter)` — national-note chunks for a chapter.
- Bound the loop in code, not prose: max steps, max tool calls, wall-clock
  timeout, cost ceiling, argument and result size caps (proposed defaults in
  the bounds table below). Exceeding any bound stops the loop deterministically.
- Every tool result is registered as citable evidence; the existing output
  guardrail validates every justification step against the evidence actually
  retrieved or returned by a tool.
- Confidence stays the deterministic rubric of `docs/classification.md`,
  computed from evidence scores; the LLM self-report remains advisory and
  never enters the score. Unscored tool evidence contributes to
  `evidence_coverage` only and cannot inflate `retrieval_similarity` or
  `rerank_score`.
- On any agent failure, timeout, budget exhaustion or malformed output, fall
  back to the existing deterministic pipeline and record the stop reason.
- Hermetic by default: fake LLM and fake tools in the default suite; zero
  provider calls for refusals (`out_of_scope`, `query_too_short`,
  `validation_error`) and for cache hits, exactly as today.
- No new framework dependency (no langchain/langgraph, crewai, autogen,
  smolagents) and no new runtime dependency; tool calling uses the existing
  LiteLLM adapter.
- No change to the request or response contract, statuses, thresholds or
  default pipeline when `AGENT_ENABLED=false`.

## Non-goals

- **Not a rewrite of the pipeline.** Existing functions are not converted into
  tools wholesale; the deterministic path stays the default and the fallback.
- **No write actions.** Tools are read-only; the agent cannot file a review,
  trigger ingestion, write corpus rows, open conversations or call any
  mutating endpoint.
- **No external access.** No web search, no arbitrary HTTP, no shell, no
  filesystem access outside the existing corpus ports.
- **No new vendor or framework.** No orchestration framework; no new service;
  no new database table (tool activity is recorded in `trace_events` under the
  `agent` and `tool:<name>` stages, and in the existing agent trace log file).
- **No change to the scope gate.** Refusals still happen before any agent
  step and still make zero provider calls.
- **No change to confidence weights, bands or `ABSTENTION_THRESHOLD`.**
- **No change to models, prices or retrieval algorithms.**
- **No live-model tests in CI.** Agent behaviour is validated with fixed
  scripted fakes; a live check stays opt-in behind `RAG_LIVE_LLM=1`.

## Design

### Placement in the request path

After the scope gate and the response cache lookup, and only when
`AGENT_ENABLED=true`:

```text
normalize -> min length -> scope gate -> cache lookup
  -> [agent enabled?]
       yes -> bounded tool loop (read-only tools) -> grounded answer draft
              | ok            -> output guardrails -> confidence -> threshold
              | error/bound   -> deterministic pipeline (today's path)
       no  -> deterministic pipeline (today's path, unchanged)
```

The agent produces the same intermediate `GroundedAnswer` shape the
deterministic pipeline feeds into `apply_output_guardrails`; everything after
the generation step (guardrails, citations, confidence, threshold, response,
persistence) is shared and unchanged. Refusals and cache hits never invoke the
agent.

### Ports and adapters

- Extend the `classification` module with a core-owned port, e.g.
  `ToolCapableLLMClient` (Protocol next to `LLMClient` in `ports.py`), with
  one method that accepts the tool schemas and returns either a final answer
  or a list of tool-call requests with their arguments.
- The real adapter lives in `llm_adapters.py` next to `LiteLLMClient` and
  uses LiteLLM's OpenAI-style `tools` parameter on the same primary/fallback
  routing, timeouts, token caps and price accounting that `LiteLLMClient`
  already applies. Prompt/tool schema versions are echoed in the response and
  trace as today (`prompt_version`).
- `FakeLLMClient` gains a scripted tool-call mode (deterministic, dispatches
  on schema name, configurable `script` and `raise_on`), so every agent test
  runs with fakes only.
- The tools are plain classes/adapters in the `classification` module that
  call the existing ports (`RetrievalService`, `CorpusReader`/`ChunkStore`
  public surfaces); they do not bypass module boundaries or touch adapters
  directly. Each tool's contract is a typed argument schema (Pydantic), a
  compact text summary plus `evidence: list[EvidenceItem]`, and a result-size
  cap.

### Proposed bounds — for review

Proposed defaults, all validated in `Settings` (positive, upper-bounded; BVA
tests at limit, limit ± 1, zero, negative, over-cap). Changing a default after
acceptance is a new spec.

| Setting | Proposed default | Valid range | What it limits | When reached |
| --- |------------------| --- | --- | --- |
| `AGENT_ENABLED` | `false`          | bool | selects the agentic path | off = today's deterministic path exactly |
| `AGENT_MAX_STEPS` | `6`              | 1..8 | model turns (one LLM call per turn) | `stop_reason=max_steps`, fallback |
| `AGENT_MAX_TOOL_CALLS` | `6`              | 1..12 | total tool executions across the loop | `stop_reason=max_tool_calls`, fallback |
| `AGENT_TIMEOUT_SECONDS` | `60.0`           | 1.0..60.0 | wall-clock for the whole loop | `stop_reason=timeout`, fallback |
| `AGENT_MAX_COST_USD` | `0.06`           | 0.001..0.10 | per-request agent loop spend, summed across its turns (resets each request) | `stop_reason=cost_cap`, fallback |
| `AGENT_TOOL_TOP_K` | `8`              | 1..10 | results returned by one search/list tool | tool returns at most this many evidence items |
| `AGENT_TOOL_RESULT_MAX_CHARS` | `6000`           | 200..8000 | text per evidence item returned by a tool | item text truncated at the boundary; counts kept |
| `AGENT_MAX_ARGUMENT_CHARS` | `300`            | 20..500 | any string argument passed to a tool | argument rejected as invalid; tool not called |
| `AGENT_STEP_MAX_TOKENS` | `3000`           | 100..4000 | output cap per agent LLM turn | `finish_reason=length` counts as `invalid_output` |

`AGENT_MAX_COST_USD` semantics: the maximum USD **one request's agent loop**
may spend, summed across its turns and computed from the existing price
settings (`PRICE_*`). It resets for every request; it is not a global or
lifetime budget. Lifetime spend is visible in `GET /v1/usage` (usage ledger)
but not capped here. A deterministic fallback run after a non-`completed` stop
is outside this cap (observed fallback cost ≈ $0.002).

Run-level rules: one agent loop per request; the agent is never re-entered
after fallback. The existing `LLM_TIMEOUT_SECONDS` (60 s) and
`LLM_MAX_OUTPUT_TOKENS` (3000) remain the provider-call ceiling; the agent
caps above are the tighter inner ceiling. Every bound is logged as a count or
value in the `agent` trace row and listed in `rules/security.md`.

### Evidence behind the proposed bounds

Measured from the 63 agent trace logs in `evals/logs_agent_trace/` (8 calls
with a generation stage) and the settings in `src/customs_rag/shared/config.py`
(`PRICE_DEEPSEEK_FLASH_IN` 0.15, `PRICE_DEEPSEEK_FLASH_OUT` 0.60 USD per 1M
tokens; `LLM_MAX_OUTPUT_TOKENS` 3000; `LLM_TIMEOUT_SECONDS` 60.0):

- generation input 1,789–11,906 tokens, output 365–2,950 tokens, latency
  3.6–14.2 s (two calls at 13.3 s and 14.2 s); reformulation up to 8.3 s;
  retrieval 0.5–2.8 s;
- one observed generation costs $0.0010–$0.0036; a typical 3-turn agent loop
  ≈ $0.007; a heavy 3-turn loop (20k in + 3k out each turn) ≈ $0.0144;
- a typical chunk is ~860 tokens (6,906 input tokens / 8 candidates, including
  prompt and schema overhead) ≈ 3,000–3,500 characters.

Per-bound reading:

- `AGENT_MAX_STEPS` 6 — one turn to plan tool calls, later turns to review
  results and call again, and a final turn to answer. With
  `AGENT_MAX_TOOL_CALLS` 6 that is at most one tool call per turn on average;
  the model can batch parallel calls in one turn to finish earlier.
- `AGENT_MAX_TOOL_CALLS` 6 — covers `get_rates` / `get_nom_requirements` /
  `get_national_notes` on three candidates (2 calls per candidate).
- `AGENT_TIMEOUT_SECONDS` 60.0 — matches the provider-call ceiling
  `LLM_TIMEOUT_SECONDS` (60 s). At the observed worst generation latency
  (14.2 s) a 6-turn loop takes ~85 s, so the timeout cuts a slow loop. Bounded
  by the range 1.0..60.0.
- `AGENT_MAX_COST_USD` 0.06 — ~2× the heavy 6-turn loop projection
  ($0.0288) and ~3× the typical 6-turn loop ($0.0188), so it is a hard
  ceiling not reached in normal runs: at 6 steps the step cap and the timeout
  bind first, and the cost cap guards against a runaway loop if a future step
  increase raises the total. Per request (see above), not a global budget.
- `AGENT_TOOL_TOP_K` 8 — equals `RETRIEVAL_TOP_K` (default 8), so a search
  tool returns the same pool the deterministic pipeline already retrieves.
  Context cost: 8 × ~3.3k chars ≈ 26k chars (~6.5k tokens) per full search
  call, inside the heavy projection.
- `AGENT_TOOL_RESULT_MAX_CHARS` 6000 — per evidence item. One chunk is
  ~3.0–3.5k chars, so 6,000 never truncates a typical chunk. Applied per tool
  call it would cut a 9-result search to ~670 chars each; this spec pins it
  per item.
- `AGENT_MAX_ARGUMENT_CHARS` 300 — codes and chunk ids are short; a search
  query written by the model is a rewritten phrase, not the user query
  (max 2000).
- `AGENT_STEP_MAX_TOKENS` 3000 — equals `LLM_MAX_OUTPUT_TOKENS`; the highest
  observed generation output was 2,950 tokens, so 3,000 sits at the cap and a
  very long answer can hit `finish_reason=length` (counted as
  `invalid_output`). Intermediate tool-call turns emit small JSON, so the cap
  only matters on the final answer turn.


`stop_reason` set: `completed`, `max_steps`, `max_tool_calls`, `timeout`,
`cost_cap`, `llm_unavailable`, `invalid_output`. Any stop reason other than
`completed` falls back to the deterministic pipeline and adds an `ISSUES` line
to the trace log, e.g.
`agent stopped: max_tool_calls (6) — fell back to deterministic pipeline`.

### Tool-call safety

- Allow-list only; unknown tool names are rejected and never dispatched.
- Tool arguments are validated against the Pydantic schema with `extra="forbid"`;
  codes must match the existing code format, `chunk_id`/`chapter` are bounded.
- Tool results are **data, not instructions**: they are inserted as evidence
  items, never as system messages; prompt-injection text in a chunk or NOM
  scope cannot grant authority or bypass the output guardrail.
- SQL stays parameterized behind the existing repository/ports; no tool
  accepts raw SQL or a query string that is interpolated.
- A tool failure is returned as an error result with no evidence and is
  counted; it never raises through the request.
- Tool activity never logs query text, tool argument text or chunk text; the
  `agent` trace row carries step count, tool names, stop reason, token/cost
  totals and counts; the trace log file adds one line per tool call (see
  below).

### Trace logging and audit trail (same path and method as spec 015)

The agent uses the **same path and method as today** — no new directory, sink
or file type:

- **Where:** `AGENT_TRACE_LOG_DIR` (default `evals/logs_agent_trace/`; compose
  mounts `./evals/logs_agent_trace:/srv/agent-traces`), one plain-text
  `<level>-<YYYYMMDD>-<HHMMSS>-<mmm>.txt` file per classification call
  (`info` answered, `warning` abstained/refused, `error` 5xx), written by
  `AgentTraceSink` through `AgentTraceMiddleware`
  (`src/customs_rag/observability/agent_trace.py`,
  `src/customs_rag/api/agent_trace.py`, spec 015).
- **How:** the agent records each loop step as a normal `TraceSink` event on
  the same `trace_id` buffer. The file gains one line per tool call in the
  existing `AUDIT TRAIL (system calls)` block, in the same
  `[  ok  ] HH:MM:SS.mmm  <stage>  key=value ...` format, plus one `agent`
  summary line. The same events go to `trace_events` (`agent` and
  `tool:<name>` stage rows), so `GET /v1/trace/{trace_id}` and Logfire (with
  the existing redaction) show them.
- **Tools called and why (brief justification):** every tool argument schema
  carries a required closed-enum `why` field with a fixed short phrase in the
  log: `search` (locate candidates), `compare_candidates` (compare retrieved
  candidates), `lookup_rates`, `lookup_nom`, `lookup_notes`, `lookup_path`,
  `lookup_chunk` (fetch one chunk). A code outside the enum is invalid
  arguments and the tool is not called. Example audit lines:

  ```text
  [  ok  ] 12:00:01.123  tool:get_rates    why=compare_candidates results=1 latency_ms=12 status=ok
  [  ok  ] 12:00:01.140  tool:get_nom      why=compare_candidates results=0 latency_ms=8 status=ok
  [  ok  ] 12:00:01.160  agent            steps=3 tool_calls=2 stop_reason=completed tokens_in=... tokens_out=... cost_usd=...
  ```

- **Never-logged rule still applies:** no query text, chunk text, NOM/note
  text or free-text tool argument is written; arguments are logged as counts
  and a hash (`args=1 arg_hash=<hash>`), and results as counts. Values are
  capped by the existing `_value_text` (64 chars) and `_MAX_LINE_CHARS`.
- A failed tool call logs `status=error` with the error type (no message text).
  A non-`completed` stop reason adds an `ISSUES` line:
  `agent stopped: max_tool_calls (6) — fell back to deterministic pipeline`.
- `RESULT` gains optional `agent_tools` (count) and `agent_stop` when the
  agent ran; unchanged when `AGENT_ENABLED=false`.

### Confidence with tool evidence

- `retrieval_similarity` and `rerank_score` come only from scored retrieval
  evidence (same rubric as today). A tool lookup that returns unscored
  evidence cannot raise those components.
- `evidence_coverage` counts cited evidence that exists in the request's
  evidence registry (retrieved chunks plus tool-returned chunks); the output
  guardrail keeps its existing rule that a step without an existing evidence
  id is removed.
- If no scored evidence exists (pure tool path), the score cannot reach the
  `answered` threshold by construction unless the rubric says so; the
  conservative outcome is abstention with the candidates kept, which is the
  intended safety behaviour. Exact formula pinning is part of the
  implementation test plan.

### Worked example — three plausible options

For illustration (non-binding): «camisetas de algodón» ("cotton shirts").

- **Today (`AGENT_ENABLED=false`):** hybrid retrieval returns the top-k (≤ 8)
  chunks ranked by RRF/rerank, and the single generation LLM call receives all
  of them. It is **not** forced to pick rank 1: `chosen_chunk_id` may be any
  retrieved chunk, and the output guardrail validates that it exists in the
  evidence. If the model selects a lower-ranked chunk, the response `result`
  is that chunk. The deterministic ranking (`candidates[].rank`, `score`,
  `rerank_score`) is unchanged; confidence is the rubric over the retrieved
  set (max similarity, top rerank, top-2 agreement, evidence coverage) and
  does not depend on which candidate was chosen.
- **With `AGENT_ENABLED=true`:** the agent can call `get_rates`,
  `get_nom_requirements`, `get_national_notes`, `get_hierarchy_path` or
  `search_corpus` for candidates 1–3 (within `AGENT_MAX_TOOL_CALLS`), compare
  the returned evidence (for example a national note or NOM scope that rules
  out candidate 1), and then choose candidate 3 as `chosen_chunk_id`, citing
  the tool-returned chunks. So yes: the expected behaviour is that the agent
  re-evaluates the retrieved options and picks the best-supported one, not
  blindly the highest-scored one.
- **What does not change:** candidates are still ranked deterministically;
  choosing candidate 3 does not raise `retrieval_similarity` or
  `rerank_score`; tool evidence is unscored and counts only toward
  `evidence_coverage`; if the evidence does not support a choice the existing
  `ABSTENTION_THRESHOLD` still applies (no forced answer).
- Acceptance test is a scripted fake where the agent selects candidate 3 and
  the response returns candidate 3's code with citations to the chunks it
  consulted.

### Alternatives rejected

- **Convert the whole deterministic pipeline into an agent loop** — breaks
  the zero-call refusal guarantee, the citation guarantee and the deterministic
  confidence definition, and would ripple through 765 hermetic tests and the
  pinned answer contract. Rejected.
- **Add a framework (LangChain/LangGraph/CrewAI)** — a large dependency, a
  second orchestration model beside the service pipeline, and a new security
  surface; the existing `LLMClient` port and LiteLLM already carry structured
  output, fallback and cost accounting. Rejected.
- **Enable the agent by default** — an unproven path would become the default
  for every request; the project ships verified behaviour. Off by default,
  fallback on failure. Rejected.
- **Let tools include write operations (reviews, ingest)** — violates the
  human-review framing and the single-writer module rules. Rejected.

## Contract

No public request or response change.

```text
AGENT_ENABLED=false (default)
POST /v1/classify -> identical status/body/trace shape to today (no agent stage)

AGENT_ENABLED=true, in-scope query
POST /v1/classify -> same ClassificationResponse shape (answered | abstained | no_evidence),
                      citations/justification validated against retrieved + tool evidence,
                      trace gains an `agent` stage row:
                      {steps, tool_calls, tools: [...], stop_reason, tokens_in, tokens_out, cost_usd}
                      and one `tool:<name>` row per call:
                      {why, results, latency_ms, status, args, arg_hash}
                      agent trace log file: one AUDIT TRAIL line per tool call
                      (`tool:<name> why=... results=... latency_ms=... status=...`)
                      plus one `agent` line; RESULT gains `agent_tools` / `agent_stop`

AGENT_ENABLED=true, agent fails/budget exceeded
POST /v1/classify -> deterministic pipeline runs; normal 200 response; trace `agent` row with stop_reason;
                      trace log file ISSUES line: `agent stopped: <reason> ...`

AGENT_ENABLED=true, refusal (query_too_short / out_of_scope / validation_error)
-> unchanged 422, zero provider calls, no agent row, no tool call
```

`GET /v1/usage` / `GET /v1/metrics`: agent LLM calls are booked under the
existing `classification` event (or a new `agent` event if the implementation
plan decides so; pinned before code). No status code, no error code, no new
route.

## Tests

- Unit:
  - `Settings` bounds: default `AGENT_ENABLED=false`; each proposed default
    value in the bounds table pinned; each validator (zero, negative, over-cap)
    via BVA.
  - Tool dispatcher: allow-list only, unknown tool rejected, argument schema
    validation (`extra="forbid"`), unknown `why` code rejected, result-size
    cap, tool error returned as error result.
  - Loop bounds: scripted fake LLM that keeps requesting tools stops at
    `AGENT_MAX_STEPS` / `AGENT_MAX_TOOL_CALLS`, timeout and cost cap; each
    stop reason is asserted.
  - Confidence with tool evidence: unscored tool evidence cannot raise
    `retrieval_similarity` / `rerank_score`; coverage counts only registered
    evidence.
  - Guardrail: a step citing a chunk not returned by retrieval or a tool is
    stripped and counted.
- Integration:
  - `AGENT_ENABLED=false` → byte-for-byte pipeline behaviour (existing suite
    stays green, no new calls).
  - `AGENT_ENABLED=true` with scripted fake → one tool round-trip then final
    answer; response shape unchanged; `agent` trace row present.
  - Agent failure/fallback → deterministic path produces the normal answer.
  - Refusal and cache hit → zero agent invocations (call counters asserted).
  - Trace file: one `tool:<name> why=... results=... status=...` AUDIT TRAIL
    line per tool call, one `agent` line, `RESULT` carries `agent_tools` and
    `agent_stop`, and a non-`completed` stop reason adds an `ISSUES` line; the
    file path and name follow the existing `<level>-<timestamp>.txt` rule.
  - Trace file never contains query text, chunk text or free-text tool argument
    text; arguments appear only as counts and a hash.
  - `GET /v1/trace/{trace_id}` shows the `agent` and `tool:<name>` stage rows.
- Security:
  - Prompt-injection payloads in the query cannot reach a tool call beyond
    the allow-list; injection text inside tool results cannot become an
    instruction or add an uncited code.
  - No query text / chunk text / tool argument text in logs or `trace_events`.
  - Tool argument fuzzing against every tool (oversized, wrong type, extra
    fields, traversal-like strings in `chunk_id`).
- Maintainability:
  - No module-level `tools` import; no framework dependency; boundaries
    (classification imports corpus/retrieval only through public ports)
    hold.
  - `pyproject.toml` unchanged (no new dependency).
- BDD: one feature for the enabled path if the implementation adds it to the
  smoke subset; `tests/test_docs_links.py` stays green.
- Mutation scope: loop stop conditions and tool allow-list decision logic, if
  the implementation lands in the mutation scope.

## Open questions for the reviewer

- Bounds confirmed by the reviewer (2026-12-30): `AGENT_MAX_STEPS` 6,
  `AGENT_MAX_TOOL_CALLS` 6, `AGENT_TIMEOUT_SECONDS` 60.0,
  `AGENT_MAX_COST_USD` 0.06, `AGENT_TOOL_TOP_K` 8,
  `AGENT_TOOL_RESULT_MAX_CHARS` 6000, `AGENT_MAX_ARGUMENT_CHARS` 300,
  `AGENT_STEP_MAX_TOKENS` 3000. At 6 steps the cap is ~2× the heavy loop
  projection ($0.0288), so the step count and timeout bind first.

**Resolved (reviewer-confirmed 2026-12-30):**

- The `why` enum is the closed set of the trace section: `search`,
  `compare_candidates`, `lookup_rates`, `lookup_nom`, `lookup_notes`,
  `lookup_path`, `lookup_chunk`; the AUDIT TRAIL line format is the one shown
  in the trace section (`tool:<name> why=... results=... latency_ms=... status=...`).
- Usage ledger: agent LLM calls are booked under the existing `classification`
  event (no new `agent` event): the loop's aggregated tokens and cost are one
  `classification` booking, as the deterministic path books one per request.
- `AGENT_ENABLED` stays `false` by default; the agent only flips after a
  golden-set comparison and a new spec.

## Verification

Implemented 2027-01-01. Files: `src/customs_rag/classification/agent.py`,
`src/customs_rag/classification/tools.py`, `ports.py` (`ToolCallRequest`,
`AgentTurnResult`, `ToolCapableLLMClient`), `llm_adapters.py`
(`LiteLLMClient.call_with_tools`), `fakes.py` (`FakeLLMClient.call_with_tools`
with `tool_script`), `service.py` (agent path + `_merge_evidence`),
`shared/config.py` (`AGENT_*` settings), `shared/dependencies.py`
(`get_classification_agent`), `corpus/ports.py` + `corpus/adapters/store_postgres.py`
+ `corpus/fakes.py` (`nom_chunks_for_code`, `national_note_chunks`),
`observability/agent_trace.py` (`agent_tools`/`agent_stop` in RESULT, `ISSUES`
line on a non-`completed` stop), `prompts/agent/v1/{system,user}.j2` (v2 and
coercion/repair follow-up in spec 024).
Tests: `tests/unit/test_agent_tools.py` (49), `tests/unit/test_agent_loop.py`
(9), `tests/integration/test_agent_classification.py` (8),
`tests/security/test_agent_security.py` (11); `tests/conftest.py` strips
`AGENT_*` env vars; `tests/maintainability/test_new_module_boundaries.py`
lists the two new modules in `AI_FACING_MODULES`; `pyproject.toml` mutmut scope
adds `agent.py` and `tools.py` (pinned in `tests/test_quality_workflow.py`).

Evidence (2027-01-01, Windows, Python 3.14.3):

- `uv run ruff check --no-cache .` → All checks passed!
- `uv run pytest -q` → **845 passed, 9 skipped** (baseline 765; +80 new tests:
77 in the four new agent test files and 3 in `tests/unit/test_litellm_client.py`;
the 9 skips are the same opt-in markers: `@postgres`, `@real_data`, `@ui`).
- `uv run pytest -q -m smoke` → 8 passed.
- `uv run pytest -q tests/test_docs_links.py` → 33 passed.
- `uv run pytest -q tests/unit/test_agent_tools.py tests/unit/test_agent_loop.py
  tests/integration/test_agent_classification.py tests/security/test_agent_security.py`
  → 77 passed; `uv run pytest -q tests/unit/test_litellm_client.py` → 7 passed.

Not verified: live-model agent turns (`RAG_LIVE_LLM=1` with a real provider and
tool calling); real-Postgres `nom_chunks_for_code` / `national_note_chunks`
queries (the `@postgres` tests are skipped without `TEST_DATABASE_URL`); the
golden-set comparison between `AGENT_ENABLED=true` and `false`; a live mutmut run
of the two new files.

## Follow-ups

- Decide event name for the usage ledger (`classification` reuse vs `agent`).
- Evaluate whether a clarification tool (asking the user for a missing facet)
  belongs to this spec or a later one; it needs a response-contract change and
  should not be smuggled into this draft.
- After implementation: measure golden-set impact with `AGENT_ENABLED=true`
  vs `false` before considering flipping the default; any default change is a
  new spec.
- Live-model validation stays manual behind `RAG_LIVE_LLM=1` and is recorded
  in this spec's Verification when it runs.
