# 007 — Abstained answer card presentation, reformulation headroom, reasoning-model fallback

- **Status:** Implemented
- **Date:** 2026-12-25
- **Scope:** `ui/answer-view.js`, `ui/app.js`, `ui/app.css`, `tests/ui/js/answer_view.test.mjs`, `tests/unit/test_ui_answer_view.py`, `tests/unit/test_litellm_client.py`, `tests/unit/test_query_processing.py`, `src/customs_rag/classification/{llm_adapters,query_processing,fakes}.py`
- **Supersedes / Superseded by:** — (extends spec 006 answer-card presentation and spec 004 LLM adapter contract; the API contract is unchanged). The abstained-card header candidate rule is amended by spec 025: the header shows the chosen candidate (`chosen_candidate`) when present, else the rank-1 candidate.

## Problem

A real consult in the UI, «Camisetas de algodon», produced an abstained card with
three visible defects:

1. The pill read `65% CONFIANZA INSUFICIENTE ⚠` and the card was forced red even
   though 65 % is in the 50–74 % yellow band of the approved rule (plan §4.7:
   ≥ 75 % green, 50–74 % yellow, < 50 % red + blinking ⚠). `confidenceState()`
   in `ui/app.js` mapped `status === 'abstained' || band === 'insufficient'` to
   `low`, overriding the score.
2. The header showed `—` instead of the fraction code, because an abstained
   answer carries `result: null`. The card still had 8 ranked candidates, the
   top one being `5208.19.91 02` (rank 1, `formatted_code`).
3. The stored answer showed `query.source = "fallback"`, `reformulation_model =
   null`, `variants = []`: the reformulation LLM call had failed silently.
   Reproduced with the real provider: `max_tokens=512` cut the reformulation
   JSON mid-string (`finish_reason = "length"`, ~547 tokens needed at 1024);
   the parse failed, `reformulate_query` fell back to the cleaned text, and
   retrieval missed the correct chapter 61 fraction (`6109.10.03` appeared only
   with the LLM reformulation). The `gpt-6-luna` fallback could not rescue it:
   it rejects `temperature=0` while reasoning is active and rejects `strict:
   true` for Pydantic schemas that omit `additionalProperties: false`.

## Goals

- An abstained card is colored by its numeric score band (65 % → yellow) while
  still being visibly marked as an abstention (dashed border, note).
- The header of an abstained card with candidates shows the rank-1 candidate
  code as a non-suggestion reference («Candidato principal · sin sugerencia»)
  instead of `—`; the collapsed row reads `Abstención · <code>`.
- The API contract is unchanged: `status = "abstained"` still carries
  `confidence.band = "insufficient"`.
- The reformulation call has enough output tokens to finish its JSON.
- The fallback model is called with parameters it accepts.

## Non-goals

- No change to the confidence rubric, the abstention threshold, or any API
  schema.
- No UI redesign; only the band mapping and the abstained header/collapsed row.

## Design

- **UI** — a new DOM-free module `ui/answer-view.js` owns the presentation
  decisions: `confidenceState` (band from the numeric score; label
  `alta/media/baja`, or `insuficiente` when there is no score),
  `answerHeadline` (result code → candidate reference → dash),
  `orderedCandidates`, `topCandidate`, `candidateCode`, `collapseDescription`.
  `ui/app.js` imports these helpers instead of keeping private copies, so the
  logic is testable with `node --test` without a browser. CSS: the abstained
  note follows the card's `data-band`; the candidate code is muted under
  `.answer.is-abstained`.
- **Reformulation** — `max_tokens=min(1024, settings.LLM_MAX_OUTPUT_TOKENS)`.
- **Adapter** — `LiteLLMClient` builds per-model kwargs: reasoning models
  (`gpt-6-luna`) get `reasoning_effort="none"` and a non-strict schema; a
  `finish_reason == "length"` answer is treated as a failure so the next model
  is tried.

## Contract

```
POST /v1/classify {"query": "Camisetas de algodon"}
→ 200 {"status": "abstained", "abstained": true, "result": null,
      "confidence": {"score": 0.6494, "band": "insufficient", ...},
      "candidates": [{"rank": 1, "formatted_code": "5208.19.91 02", ...}, ...]}
```

Unchanged. The UI renders this card yellow with the candidate code in the header.

## Tests

- Unit (JS, `node --test tests/ui/js/answer_view.test.mjs`, wrapped by
  `tests/unit/test_ui_answer_view.py`, skipped when `node` is absent):
  11 cases — 65 % abstained is `mid`/`media`; < 50 % abstained is `low`/`baja`;
  raw-score thresholds (0.746 mid, 0.75 high); score-less abstention keeps
  `insuficiente`; message `confidence_score` fallback; abstained headline shows
  the rank-1 candidate code and tag; no-candidate abstention shows `—`;
  answered headline; rank ordering; collapsed-row description.
- Unit (Python): `tests/unit/test_litellm_client.py` — primary strict +
  temperature 0; fallback `reasoning_effort="none"` + `strict=False`;
  `finish_reason="length"` falls back; both failing raises `LLMUnavailableError`.
  `tests/unit/test_query_processing.py::test_reformulation_leaves_token_headroom_for_truncation`.
- BDD/UI Gherkin: unchanged (no existing scenario asserted the red abstained
  band or the dash).
- Contract/security/performance: unaffected.

## Verification

- `uv run ruff check .` → All checks passed!
- `uv run pytest -q` → 510 passed, 8 skipped.
- `uv run pytest -q -m smoke` → 8 passed.
- `node --test tests/ui/js/answer_view.test.mjs` → 11 passed.
- `uv run python scripts/e2e_no_llm.py` → 22 passed, 0 failed.
- Compose rebuilt (`docker compose up -d --build api web`), four services
  healthy. Headless Chromium against `http://localhost:8501` reading the stored
  conversation: the 65 % abstained card has `data-band="mid"`, pill class
  `confidence conf-mid`, header code `5208.19.91 02`, tag `Candidato principal ·
  sin sugerencia`, note color `rgb(138, 90, 0)` (the `--conf-mid` amber), no
  console errors; collapsed rows read `Abstención · 5208.19.91 02`.
- Not verified: a new real-LLM consult after the fix (the user runs the
  cost-bearing LLM tests via the UI); the live path was diagnosed with direct
  provider probes before the change (`512` truncates at `finish_reason=length`,
  `1024` returns valid JSON).

## Follow-ups

- The `gpt-6-luna` fallback path is verified hermetically (fake litellm) but
  not against the live provider after the change.
- Run one real-LLM consult for «Camisetas de algodon» from the UI and record the
  observed `query.source`, top candidate and confidence in a follow-up note.
