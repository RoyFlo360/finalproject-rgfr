# 025 — Abstained card shows the chosen candidate, not the retrieval rank-1

- **Status:** Implemented
- **Date:** 2027-01-01
- **Scope:** `src/customs_rag/classification/schemas.py`, `src/customs_rag/classification/service.py`, `ui/answer-view.js`, `tests/ui/js/answer_view.test.mjs`, `tests/unit/test_chosen_candidate.py`, `tests/integration/test_agent_classification.py`, `docs/classification.md`, `docs/glossary.md`, `docs/data-flows.md`, `docs/decisions.md`, `rules/api.md`, `specs/README.md`, `specs/007-abstained-card-and-reformulation.md`
- **Supersedes / Superseded by:** amends the abstained-card header rule of spec 007 (rank-1 candidate) — the header now prefers the chosen candidate; complements spec 023/024

## Problem

With the agent enabled (`AGENT_ENABLED=true`), a live consult «Agua mineral sin
gas embotellada» (trace `warning-20270101-152303-210.txt`, request
`req_c780eff42dc507f3`) completed (`agent_stop=completed`, `agent-v2`, 4 tool
calls) and its justification correctly argued for 2201.10.02 «Agua mineral» —
but the answer was `abstained` (confidence 0.5981 < 0.70) and the card header
showed `2705.00.01 00` «Gas de hulla, gas de agua…» with «Candidato principal ·
sin sugerencia».

Cause (verified from the stored `conversation_messages.answer_json`):

- `status="abstained"` ⇒ `result=null`; the response did not say which chunk the
  generator chose (`guard.chosen_chunk` was `chunk_node_22011002`, candidate
  rank 3);
- the UI (`answerHeadline` / `collapseDescription`) fell back to
  `topCandidate(answer)` = `candidates[0]` = the retrieval rank-1 (2705.00.01 00,
  RRF score 0.0932 vs 0.0848 for 2201.10.02, reranker unavailable);
- confidence is the deterministic rubric over the retrieval candidates
  (retrieval_similarity = rerank = 0.4556 because the NoopReranker returns no
  rerank score, agreement 0.8614, coverage 1.0 → 0.5981); the model's choice
  does not change the score by design (spec 023).

The same mismatch can occur in the deterministic path whenever the LLM picks a
lower-ranked candidate and the answer abstains.

## Goals

- Add an optional `chosen_candidate` to `ClassificationResponse`: the candidate
  the generator chose (the `result` candidate when answered; the model's pick on
  an abstained answer).
- The abstained card header and the collapsed row show the chosen candidate when
  present, and fall back to the rank-1 candidate otherwise (unchanged when the
  field is absent/null).
- No change to the confidence rubric, `ABSTENTION_THRESHOLD`, candidate ranking
  or the `candidates` list.

## Non-goals

- No change to confidence or abstention semantics (spec 023 keeps the
  deterministic rubric; the agent's choice never inflates the score).
- No change to the retrieval ranking or the `candidates` order.
- No UI redesign: the tag «Candidato principal · sin sugerencia» stays.

## Design

- `schemas.py`: `ClassificationResponse.chosen_candidate: Candidate | None =
  None` (additive, optional; old cached responses validate with `None`).
- `service.py`: `_chosen_candidate(guard.chosen_chunk, candidates)` returns the
  ranked `Candidate` with the same `chunk_id` when it is in `candidates`, or a
  synthesized `Candidate(rank=0, ...)` from the chunk metadata (tool-returned
  evidence outside the ranking); `None` when no chunk was chosen. Set on the
  main response path; the `no_evidence` response leaves it `None`.
- `ui/answer-view.js`: new `headlineCandidate(answer)` — `answer.chosen_candidate`
  when it carries a code, else `topCandidate(answer)`; `answerHeadline` and
  `collapseDescription` use it.

## Contract

```text
abstained: result = null,
           candidates = [...ranked retrieval candidates...],
           chosen_candidate = {rank, code, formatted_code, chunk_id, score, rerank_score, reason} | null
answered:  chosen_candidate = the candidate matching result (its rank in candidates)
no_evidence: chosen_candidate = null
```

No status, error code or route change. Existing responses without the field keep
the previous rank-1 header (field default `None`).

## Tests

- Unit: `tests/unit/test_chosen_candidate.py` — ranked candidate returned by
  `chunk_id`; synthesized candidate for tool evidence outside the ranking;
  `None` without a chosen chunk.
- Integration: `tests/integration/test_agent_classification.py`
  `test_abstained_agent_answer_exposes_the_chosen_candidate_not_rank_one` — the
  abstained agent answer keeps `candidates[0]` = 0402.10.01 while
  `chosen_candidate` is chunk_61091003 / 6109.10.03 (rank 3).
- JS (`tests/ui/js/answer_view.test.mjs`): abstained header prefers
  `chosen_candidate` over rank-1; falls back to rank-1 when empty/null.

## Verification

Evidence (2027-01-01, Windows, Python 3.14.3):

- `uv run ruff check --no-cache .` → All checks passed!
- `node --test tests/ui/js/answer_view.test.mjs` → 13 tests, 13 pass.
- `uv run pytest -q tests/unit/test_chosen_candidate.py tests/integration/test_agent_classification.py tests/unit/test_ui_answer_view.py` → 16 passed.
- `uv run pytest -q` → 853 passed, 9 skipped.
- `uv run pytest -q -m smoke` → 8 passed.
- `uv run pytest -q tests/test_docs_links.py` → 33 passed.

Not verified: a live rerun of the water consult in the browser showing the
abstained header with 2201.10.02.

## Follow-ups

- Rebuild the image / restart the API and rerun «Agua mineral sin gas
  embotellada»: the abstained card header should show 2201.10.02 with the
  «Candidato principal · sin sugerencia» tag while the justification stays.
- Optional: installing `sentence-transformers` would enable the cross-encoder
  (rerank score independent of retrieval similarity) and may lift such answers
  above the 0.70 threshold.
