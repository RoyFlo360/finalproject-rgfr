# Testing rules

This project is built **TDD-first** with **BDD** for behaviour. The suite is
the regression gate: if it needs a network, a real provider key or a real LLM to
pass, it does not belong in the default suite.

## 1. Methodology

- **TDD**: write the failing test first, then the smallest code that passes,
  then refactor. The red state is observed, not assumed.
- **BDD**: behaviours that a user or an operator can observe are described in
  Gherkin (`.feature`) before implementation. Features are executable through
  step definitions and double as **smoke tests**.
- **White-box testing**: unit tests that know the internals (decision tables,
  branches, pure functions, chunker strategies, cleaning routing).
- **Gray-box testing**: integration tests that drive a public surface and
  inspect internal state (trace rows, ingest run reports, DB rows, log events).
- **Black-box testing**: contract, API, UI and end-to-end tests that know only
  the contract.

All three box levels are required for a new subsystem.

## 2. Test categories (all first-class)

| Category | What it proves |
| --- | --- |
| Unit (white-box) | Pure logic: schemas, validators, chunking, parsing, cleaning routing, confidence rubric, decision tables |
| Integration (gray-box) | Pieces wired together: API status/body, dependency overrides, repository round-trips, pipeline stage order |
| Contract | Route/OpenAPI, UI-consumed routes, DuckDB read contract, chunk metadata schema, LLM structured-output schema |
| Functional (API) | Each endpoint: success shape, validation matrix, every documented error branch |
| Non-functional — maintainability | Import boundaries, no import-time I/O, lint, complexity ceilings, module dependency direction |
| Non-functional — security | Injection, hostile input, caps, secrets, log hygiene, file-upload safety, prompt-injection guardrails |
| Performance | Bounded workload: call counts, batching, linearity, generous wall-clock ceilings |
| UI (Playwright) | JS web UI flows driven by Gherkin |
| End-to-end | Whole stack with a **mocked LLM** by default; **live LLM** behind a flag |
| Evals | Golden set: retrieval and generation quality, thresholds gated in code |
| Regression | Full hermetic suite; must never shrink without an explanation |
| Smoke | Fast Gherkin subset tagged `@smoke`, run on every CI trigger |
| Mutation | Decision logic is actually tested (mutation score on scoped files) |

## 3. Test doubles and the LLM flag

- **Default suite is hermetic**: no network, no real provider key, no real LLM.
  Use a fake/stub LLM that answers structured calls by inspecting
  `response_model` and returning a valid instance (or a scripted invalid one for
  negative tests).
- **Never let a mutated default reach a real model.** A `live_llm` test is
  skipped unless explicitly enabled.
- **Flag**: `RAG_LIVE_LLM=1` (and pytest marker `live_llm`) enables real-provider
  tests. They are opt-in, cost-bounded, never in the default CI job, and run in a
  separate scheduled or manually dispatched job with the real key in secrets.
- **Mock mode tests logic**; **live mode validates model behaviour** (prompt
  conformance, refusal, citation coverage, latency/cost observation). Both must
  exist for the generation path.
- Provider/model calls go through a seam (`LLMClient` protocol) so
  `app.dependency_overrides` can substitute the double.

## 4. Required techniques

- **Boundary value analysis (BVA)** for every numeric/string bound: at limit,
  limit ± 1, zero, negative, very large, empty, null.
- **Equivalence partitioning** for enums, kinds, levels, formats, status codes.
- **Decision tables** for branching policy: cleaning routing
  (valid/quarantined/discarded), guardrail decisions, abstention logic,
  confidence thresholds. One test per column of the table.
- **Pairwise testing** for configuration matrices (retrieval mode × rerank ×
  strategy × format × snapshot mode). Generate the combinations from a documented
  pairwise set, not by hand-picking three cases.
- **State transition testing** for: ingest run lifecycle
  (`queued → running → completed | failed`; `unchanged` is a terminal no-op),
  dataset snapshot
  lifecycle (`active → superseded`), API request lifecycle where applicable.
  Cover every valid transition, every invalid transition, and the terminal
  states.
- **Cause–effect / negative testing** for every "not mentioned" value and every
  malformed input.

## 5. API testing requirements

For every endpoint:

1. **Happy path** — status, full response body, declared `response_model`.
2. **Schema tests** — response validates against the Pydantic model; error body
   shape matches the documented contract; OpenAPI schema matches.
3. **Validation matrix** — every bound, enum, required field, unknown field.
4. **Edge cases** — null, empty string, whitespace-only strings, empty
   characters, emojis, CJK/kanji, combining accents, very long strings, NUL
   bytes, CRLF, duplicate keys.
5. **SQL injection** — payloads (`' OR 1=1--`, `'; DROP TABLE`, stacked queries,
   comment forms) in every free-text field; assert parameterized behaviour and no
   error leakage.
6. **Bad endpoint tests** — unknown path → 404, wrong method → 405, malformed
   JSON → 422/400, wrong content-type, oversized payload → 413/422.
7. **Error handling** — every error branch is logged (structured event with
   run/request id), returns an elegant, actionable message (retry guidance, "no
   data available", or the specific missing field), never crashes the app, and
   never leaks a stack trace or secret.
8. **No secret or exception text in responses.**

Error-handling tests assert both the response and the emitted log event.

## 6. UI testing (Playwright + Gherkin)

- Gherkin `.feature` files under `tests/ui/features/` describe the JS web UI
  user-visible behaviours (ask, see citations, see confidence, see abstention,
  chats sidebar, prior-consult dropdown, Admin Panel preferences, upload/ingest,
  off-topic refusal, short-query error, health).
- Step definitions drive Playwright against the running UI (compose or local),
  with stable selectors; no timing sleeps — wait on element state.
- UI tests run against the **mocked LLM** mode by default; a `@live_llm` tag
  opts into the real model.
- A smoke tag `@smoke` selects a fast subset for every CI run.
- Failure screenshots/traces are saved as artifacts.

## 7. Gherkin layout

```text
tests/
  bdd/features/*.feature        # API/behaviour smoke features
  bdd/steps/                    # step definitions (pytest-bdd)
  ui/features/*.feature         # JS web UI features
  ui/steps/                     # Playwright step definitions
  ...unit/integration/contract/security/performance modules
```

Tag conventions: `@smoke`, `@regression`, `@ui`, `@contract`, `@security`,
`@performance`, `@live_llm`.

## 8. Contract testing

- **Route contract**: every route the JS web UI calls exists in the
  OpenAPI schema (`scripts/check_contract.py`, JSON contract of consumed routes).
- **Schema contract**: request/response models are Pydantic; tests pin fields,
  types, bounds and defaults.
- **Chunk metadata contract**: required citation keys are asserted on every
  chunk produced by the principal chunker.
- **DuckDB contract**: expected views and columns are asserted before
  ingestion; a missing column fails closed.
- **LLM output contract**: structured generation output validates against its
  Pydantic schema; a malformed model response is rejected by the guardrail.
- Contract tests are part of the hermetic suite and are CI-gated.

## 9. Suites

- **Regression**: the whole default suite. Baseline count is recorded and a
  suite that drops without explanation is a regression.
- **Smoke**: `-m smoke` — fast, hermetic, covers the critical path
  (ask → retrieve → answer → citations; ingest a small snapshot; health).
- **Security**: `-m security` — always in CI.
- **Performance**: bounded ceilings, deterministic fakes; nightly is fine for
  the heavier ones.
- **Live LLM / evals**: separate job, never blocking the default CI, but
  scheduled so model quality is watched.

## 10. Mutation testing

- Scope to decision logic: confidence rubric, fusion, rerank wrapper,
  cleaning routing, guardrail decisions, **domain-scope gate (§4.14 of the
  plan)**, agent loop stop conditions and tool allow-list (spec 023), chunker
  selection, abstention.
- Run with `mutmut` in the Linux container (mutmut does not run natively on
  Windows).
- Report the **mapped** mutation score and the unmapped count separately.
- Triage every survivor: killed-but-misreported, equivalent, or not worth
  killing. Never lower the threshold to hide a survivor.
- A mutated default must not reach a real model (autouse fixture stubs
  factories).

## 11. Maintainability and security as first-class

- **Maintainability**: tests assert import direction (no backwards imports
  between packages), no import-time I/O or network, lazy heavy imports
  (torch, cross-encoder, pdf libs), no module globals for singletons, lint clean.
- **Security**: malicious payloads to every endpoint, upload path traversal,
  oversized files, zip bombs, secret leakage in logs/errors, prompt-injection
  payloads into retrieval and generation, guardrail refusal paths, **the
  domain-scope gate (off-topic queries refused with zero provider calls; a
  false-positive corpus of real product queries including food)**, dependency
  audit, secret scanning.
- Both sets live in the suite with markers and are CI-gated.

## 12. CI

- `.github/workflows/ci.yml`: `lint` (ruff) gates everything; then `image`
  (Docker build + push to GHCR, immutable `:sha-<commit>` tag) and `regression`
  (hermetic `pytest -q`, no LLM) run in parallel; then `smoke` (mocked-LLM smoke
  subset, docs links, route contract) and `ui-smoke` (headless Chromium `@ui`)
  run in parallel; `image-verified` promotes the image only when all four passed.
  `tests/test_ci_workflow.py` pins the graph; see `docs/operations.md`.
- Heavy or paid jobs — mutation, performance, live LLM, evals — are scheduled
  or manually dispatched, never on every push.
- Real keys are never in the repo or CI logs; only dummy syntactically valid
  keys for hermetic config tests.
- A new push to the same branch cancels the previous run.

## 13. Evidence

- Report the exact command and its output summary. A test that did not run is
  not evidence.
- A change that touches behaviour adds or updates at least one test in the
  affected category, and the full default suite stays green.
- Manual-only surfaces (real provider latency/cost, real container behaviour,
  model quality) are verified by hand and recorded in the spec.
