# 009 — Scope-gate classifier budget: output tokens and timeout

- **Status:** Implemented
- **Date:** 2026-12-27
- **Scope:** `src/customs_rag/shared/config.py`, `src/customs_rag/classification/scope_gate.py`, `src/customs_rag/classification/fakes.py`, `tests/unit/test_scope_gate.py`, `tests/unit/test_config.py`, `plan.md` §4.14, `docs/classification.md`, `docs/data-flows.md`, `docs/operations.md`, `docs/technologies.md`, `docs/decisions.md`, `rules/security.md`, `specs/004-classification-api.md`, `specs/README.md`, `AGENTS.md`, `.env.example`, `README.md`
- **Supersedes / Superseded by:** supersedes the `≤ 16 tokens / 2 s timeout` classifier budget in plan §4.14 and spec 004; the decision table, the refusal contract and the degradation rule are unchanged

## Problem

A brand-only product query such as «Mac Book pro» is refused with HTTP 422
`out_of_scope` (reason `other_domain`). Observed on the live stack 2026-12-27
(`trace_events`, `tr_a2f72f5ac69d9f86`, `req_1a1946fe79ed6960`):
`chars=12`, `decision=out_of_scope`, `via=degraded`, `llm_calls=1`,
`reason_code=other_domain`.

The query has no customs vocabulary, no lexicon token (`mac`, `book`, `pro` are
not in `corpus_lexicon`) and no off-topic intent, so the decision table sends it
to the tiny scope classifier. `ScopeGate._classify` calls the classifier with
`max_tokens=16` and `timeout=2.0` (`src/customs_rag/classification/scope_gate.py`).
The real provider (`deepseek/deepseek-flash`, fallback `gpt-6-luna`) needs far
more than 16 completion tokens to finish the structured JSON. Reproduced
directly against the live provider:

| Query | Budget | Result |
| --- | --- | --- |
| «Mac Book pro» | `max_tokens=16, timeout=2.0` | `LLMUnavailableError` in 5.97 s (`ValueError`: `finish_reason=length` on the fallback) |
| «Mac Book pro» | `max_tokens=64, timeout=10.0` | `{"in_scope": true, "reason_code": "product_classification"}`, `tokens_out=39` |
| «Mac Book pro» | `max_tokens=128, timeout=10.0` | `in_scope=true`, `tokens_out=42` |

A probe over ambiguous queries at `max_tokens=128` / `timeout=10.0` showed
`tokens_out` between 15 and 93 (e.g. «iPhone 15 Pro Max» 37, «PlayStation 5»
46, «Dell XPS 13» 50, «blorg zzz quinientos» 20, «una consulta rara sin
patrones» 93) and wall-clock latency between 0.66 s and 4.75 s. So both the
16-token cap and the 2 s timeout are too small for the real providers.

When the classifier fails, the plan's degradation rule applies:
`product_grounding ⇒ in_scope`, otherwise `out_of_scope`. Because «Mac Book pro»
has no product grounding, the degraded verdict refuses a real product query.
The prompt edit that made the refusal go away (`{{ query }} para importar a
Mexico` in `prompts/query_reformulation/v1/user.j2`) was a workaround that only
added a customs signal; it was reverted (2026-12-27) and is not part of this
spec.

## Goals

- The scope classifier gets enough output tokens and time to finish its JSON
  against the real provider, so ambiguous product queries such as «Mac Book pro»
  are judged `in_scope` by the classifier instead of degrading.
- Both budgets live in `Settings` (`SCOPE_GATE_MAX_TOKENS`,
  `SCOPE_GATE_TIMEOUT_SECONDS`), not as magic numbers in `scope_gate.py`.
- The 5-row decision table, the refusal contract, the zero-call rule and the
  degradation rule are unchanged.
- `plan.md` §4.14 and the docs/rules that quote the old `≤ 16 tokens / 2 s`
  budget are updated to the new values.

## Non-goals

- No change to the deterministic screen, the off-topic patterns, the lexicon or
  the classifier prompts.
- No change to the degradation rule (`product_grounding ? in_scope : out_of_scope`).
- No change to the query reformulation prompt (reverted; the reformulation cap
  stays `min(1024, LLM_MAX_OUTPUT_TOKENS)`).
- No new provider call for deterministic rows.

## Design

- `Settings` (`src/customs_rag/shared/config.py`):
  - `SCOPE_GATE_MAX_TOKENS: int = Field(default=256, gt=0)` — headroom over the
    observed 15–93 completion tokens; a reasoning model on the fallback path
    can spend more than the bare JSON, so 256 leaves margin while still being
    a tiny bounded call.
  - `SCOPE_GATE_TIMEOUT_SECONDS: float = Field(default=10.0, gt=0)` — observed
    real-provider latency for the classifier is 0.66–4.75 s per call, so 2 s
    timed out. 10 s per attempt is the bound; the primary + fallback sequence
    shares the same `LiteLLMClient` fallback path.
- `ScopeGate._classify` (`src/customs_rag/classification/scope_gate.py`):
  `max_tokens=self.settings.SCOPE_GATE_MAX_TOKENS`,
  `timeout=self.settings.SCOPE_GATE_TIMEOUT_SECONDS`.
- `FakeLLMClient` records `last_timeouts[schema_name] = timeout` next to
  `last_max_tokens` so the budget is assertable hermetically.
- Alternative rejected: hardcode larger numbers in `scope_gate.py` (cannot be
  tuned without a code change, inconsistent with `SCOPE_GATE_*` booleans).
- Alternative rejected: relax the degradation rule to treat an ungrounded
  ambiguous query as `in_scope` (changes the approved plan §4.14 contract and
  would let arbitrary garbage through the gate instead of fixing the classifier
  budget).

## Contract

```
scope_gate classifier call:
  max_tokens = settings.SCOPE_GATE_MAX_TOKENS        (default 256)
  temperature = 0.0
  timeout = settings.SCOPE_GATE_TIMEOUT_SECONDS      (default 10.0)
```

No HTTP contract, status code or error body changes. The classifier output
schema (`ScopeVerdict {in_scope, reason_code}`) is unchanged.

## Tests

- Unit (`tests/unit/test_scope_gate.py`):
  - the ambiguous-row classifier call receives `max_tokens` above the old 16
    (default 256) and a timeout above the old 2.0 (default 10.0);
  - an ambiguous brand-only query («Mac Book pro») takes the classifier path and
    returns `in_scope=True`, `via="classifier"`, `llm_calls=1`;
  - existing decision-table, false-positive corpus, off-topic corpus (zero
    calls), cache and degraded-path tests remain green.
- Unit (`tests/unit/test_config.py`): defaults for the two new settings and
  `gt=0` rejection.
- Integration / security / performance: unchanged expectations (0 calls for
  deterministic rows; 1 scope call for ambiguous rows).

## Verification

Run 2026-12-27 on Windows, Python 3.14.3 (real-provider probes were small
scope-classifier-only calls; the same diagnostic probes the spec cites):

- `uv run pytest -q tests/unit/test_scope_gate.py tests/unit/test_config.py` →
  `85 passed`.
- `uv run pytest -q` → `521 passed, 8 skipped` (opt-in `@postgres` / `@ui`).
- `uv run pytest -q -m smoke` → `8 passed`.
- `uv run pytest -q tests/test_docs_links.py` → `33 passed`.
- `uv run ruff check .` → `All checks passed!`.
- Live-provider probe of the classifier before the fix: «Mac Book pro» at
  `max_tokens=16, timeout=2.0` → `LLMUnavailableError` in 5.97 s
  (`ValueError`, `finish_reason=length`).
- Same query at `max_tokens=64, timeout=10.0` →
  `{'in_scope': True, 'reason_code': 'product_classification'}` in 0.96 s
  (`tokens_out=44`); at `max_tokens=128, timeout=10.0` → `in_scope=True`
  (`tokens_out=42`).
- Budget sweep at `max_tokens=128, timeout=10.0`: «iPhone 15 Pro Max»
  `tokens_out=37` in_scope, «PlayStation 5» `46` in_scope, «Dell XPS 13» `50`
  in_scope, «blorg zzz quinientos» `20` out of scope, «una consulta rara sin
  patrones» `93` out of scope; wall-clock 0.66–4.75 s per call.
- `prompts/query_reformulation/v1/user.j2` restored with `git checkout`
  (working-tree edit reverted; `git status` shows it clean).

Not verified: `@postgres` suite (skipped; local Postgres at `127.0.0.1:55432`
was down this session; this change touches no schema or SQL); `@ui` Playwright
suite (Python `playwright` package not installed; MCP browser used for the UI
checks of spec 008); a full cost-bearing `/v1/classify` consult for «Mac Book
pro» after the fix (user runs live LLM tests via the UI).

## Follow-ups

- Optional: re-run the live probe of «Mac Book pro» end-to-end from the UI and
  record `query.source`, status and confidence (cost-bearing; user runs it).
