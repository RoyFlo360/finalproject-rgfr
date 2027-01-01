# 024 — Agent answer coercion, repair turn, and trace INPUT/TOOLS sections

- **Status:** Implemented
- **Date:** 2027-01-01
- **Scope:** `src/customs_rag/classification/agent.py`, `prompts/agent/v2/`, `src/customs_rag/api/agent_trace.py`, `src/customs_rag/observability/agent_trace.py`, `docs/observability.md`, `docs/classification.md`, `docs/architecture.md`, `rules/security.md`, `tests/unit/test_agent_loop.py`, `tests/unit/test_agent_trace.py`, `tests/integration/test_agent_classification.py`
- **Supersedes / Superseded by:** amends part of spec 015's "never the query text" rule for the local trace log file only; complements spec 023

## Problem

Four live agent runs on 2027-01-01 stopped early instead of producing an answer:

- `warning-20270101-144230-236.txt` — `stop_reason=invalid_output`, 3 steps, 4 tool calls
- `warning-20270101-144320-754.txt` — `stop_reason=invalid_output`, 3 steps, 5 tool
  calls (the reported «Agua mineral sin gas embotellada en plastico pet»
  attempt: it abstained at 63 % and the UI showed the rank-1 deterministic
  candidate 2705.00.00 00)
- `warning-20270101-144528-558.txt` — `stop_reason=invalid_output`, 3 steps, 5
  tool calls
- `warning-20270101-144657-822.txt` — `stop_reason=max_tool_calls`, 3 steps, 6
  tool calls

The agent collected good evidence (hierarchy paths, rates, NOM, notes) and then
discarded it because its final JSON did not pass `GroundedAnswer.model_validate`:
the agent prompt did not describe the shape of `missing_evidence` (the model
sent strings, the schema requires objects with `kind`, `detail`,
`needed_to_decide`) and `step` numbers were optional in practice. Every
invalid output fell back to the deterministic pipeline, which abstained, so the
answer shown was the deterministic rank-1 candidate (2705, a gas heading
matched on the generic words «agua»/«gas»), not a water heading.

Operators also asked for two things the trace log did not show:

- the user input and the reformulated search query (`query_info.reformulated`)
  are not in the trace file;
- the tools the agent called and its brief justification (`why`) only appear
  interleaved in the `AUDIT TRAIL` as `tool:<name>` lines; there is no
  dedicated `TOOLS` section.

## Goals

- Coerce a usable final answer from tolerant model JSON (`_coerce_grounded_answer`):
  accept `missing_evidence` as strings or objects, `evidence_chunk_ids` as a
  string or list, and a missing `step` number (index fallback); require a
  non-empty `chosen_chunk_id` and at least a summary or a missing-evidence item.
- Give the model one repair turn: on an invalid final answer, append the
  assistant output and `prompts/agent/v2/repair.j2`, and continue within the
  existing step/time/cost bounds. Still bounded: the repair turn consumes a step.
- Move the agent prompts to `agent/v2` (`prompts/agent/v2/system.j2`,
  `user.j2`, `repair.j2`): explicit JSON shape for `missing_evidence` objects
  and `steps`, plus a rule to prefer the fraction that describes the described
  product over a heading that matches only a generic word.
- Add an `INPUT` section to the trace log with `user_query`, `search_query`
  and `query_variants`, printed in full (newlines collapsed).
- Add a `TOOLS (agent calls)` section to the trace log listing each call with
  its `why` code and brief phrase (e.g. `why=lookup_rates (look up IGI/IGE rates)`),
  `results`, `status` and `latency_ms`.
- Record the audit trade-off: the local, git-ignored trace log file now
  contains the query text and reformulated query; structured logs,
  `trace_events`, Logfire and chunk/argument values remain redacted.

## Non-goals

- No change to the public API, statuses, thresholds, confidence rubric or the
  deterministic pipeline.
- No query text in structured logs, `trace_events` or Logfire (spec 015's
  never-logged list still applies to those sinks).
- Chunk text, NOM/note text and tool argument values are still never written to
  the trace file; arguments stay counts + `arg_hash`.
- No new dependency, no new table, no change to the agent bounds.

## Design

### Agent coercion and repair (`classification/agent.py`)

```text
final turn content
  -> _coerce_grounded_answer(content): GroundedAnswer | None
       None (no usable chosen_chunk_id / no summary or missing_evidence)
         -> steps remain and deadline not reached?
              yes: append assistant content + repair.j2, continue loop (counts a step)
              no : stop_reason=invalid_output, fallback to deterministic
       GroundedAnswer -> stop_reason=completed
```

`AGENT_PROMPT_VERSION = "agent-v2"`, prompts rendered from `prompts/agent/v2/`
(`system.j2`, `user.j2`, `repair.j2`); `prompts/agent/v1/` stays as history.

### Trace sections (`observability/agent_trace.py`, `api/agent_trace.py`)

- `mark_classification` copies `user_query`, `search_query` and
  `query_variants` from `answer.query` into the details passed to the trace
  sink (`ClassificationResponse.query.text`, `.reformulated`, `.variants`).
- `render_trace` pops those keys into an `INPUT` section before `AUDIT TRAIL`
  (full text, no 64-char value cap; newlines collapsed).
- After `AUDIT TRAIL`, when tool events exist, `render_trace` adds
  `TOOLS (agent calls)` with one numbered line per `tool:<name>` event:
  `1. get_nom_requirements  why=compare_candidates (compare retrieved candidates) results=0 status=ok latency_ms=140.0`.
- `RESULT` keeps the remaining fields; `agent_tools` / `agent_stop` are
  unchanged.

## Contract

```text
Trace file sections (answered call with agent):
  SESSION -> INPUT (user_query, search_query, query_variants) -> AUDIT TRAIL
          -> TOOLS (agent calls) -> RESULT -> ISSUES

INPUT:
  user_query   : Agua mineral sin gas embotellada en plastico pet
  search_query : agua mineral sin gas embotellada en plástico PET
  query_variants : 3

TOOLS (agent calls):
  1. get_rates              why=lookup_rates (look up IGI/IGE rates) results=1 status=ok latency_ms=1.25
  2. get_nom_requirements   why=lookup_nom (look up NOM requirements) results=1 status=ok latency_ms=176.98
```

No API change; `trace_events` and Logfire payloads are unchanged (no query
text). The `agent` trace row gains no new fields.

## Tests

- Unit: `test_agent_loop.py` — repair turn completes after an invalid first
  answer (`steps == 2`, `agent_calls == 2`); `_coerce_grounded_answer` accepts
  string `missing_evidence` and missing `step`; rejects payloads without
  `chosen_chunk_id`.
- Unit: `test_agent_trace.py` — `render_trace` produces the `INPUT` and
  `TOOLS (agent calls)` sections with the `why` phrase, results/status and no
  `user_query` left inside the `RESULT` block.
- Integration: `test_agent_classification.py` — the trace file with the agent
  path contains `TOOLS (agent calls)`, the numbered tool line and the `INPUT`
  query; chunk text and NOM text are still absent.
- Existing tests updated: the trace-file tests now expect the query in `INPUT`
  (spec 024) instead of asserting it is absent; `test_agent_stops_on_invalid_output`
  pins `AGENT_MAX_STEPS=1` so no repair turn is possible.

## Verification

Evidence (2027-01-01, Windows, Python 3.14.3):

- `uv run ruff check --no-cache .` → All checks passed!
- `uv run pytest -q tests/unit/test_agent_trace.py tests/integration/test_agent_classification.py tests/unit/test_agent_loop.py tests/unit/test_agent_tools.py tests/security/test_agent_security.py` → 104 passed.
- `uv run pytest -q` → 849 passed, 9 skipped (same opt-in skips).
- `uv run pytest -q -m smoke` → 8 passed.
- `uv run pytest -q tests/test_docs_links.py` → 33 passed.

Not verified: a live-model rerun of «Agua mineral sin gas embotellada en plastico
pet» after the v2 prompt and coercion (needs a provider key and `AGENT_ENABLED=true`).

## Follow-ups

- Re-run the water query live with `AGENT_ENABLED=true` and confirm the agent
  completes and prefers a water heading (e.g. 2201.10.02 / NICO 01
  «Agua mineral») over the gas heading matched by the generic word «gas».
- Decide whether the deterministic fallback should also show `INPUT` in its
  trace file (it now does via the same `mark_classification` details).
