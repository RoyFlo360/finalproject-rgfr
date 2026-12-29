# 019 — Reranker enabled by default (lazy cross-encoder, graceful no-op)

- **Status:** Implemented
- **Date:** 2026-12-29
- **Scope:** `src/customs_rag/shared/config.py`, `src/customs_rag/retrieval/rerank.py`, `tests/unit/test_config.py`, `tests/unit/test_rerank.py` (new) or `tests/integration/test_retrieval_service.py`, `tests/unit/test_litellm_client.py` unaffected, `docs/retrieval.md`, `docs/operations.md`, `docs/technologies.md`, `docs/decisions.md`, `rules/retrieval.md`, `README.md`, `AGENTS.md`, `specs/README.md`
- **Supersedes / Superseded by:** supersedes the `RERANK_ENABLED=false` default recorded in plan §9.10/spec 003; the retrieval contract is unchanged

## Problem

`docs/README.md`, `AGENTS.md` and `rules/README.md` list "reranker default-on"
as the remaining PLANNED item. `RERANK_ENABLED` defaults to `false`, so the
optional cross-encoder (`cross-encoder/mmarco-mMiniLMv2-L12-H384-v1`) never runs
even when `sentence-transformers` is installed; retrieval ranks only by RRF.

## Goals

- `Settings.RERANK_ENABLED` default becomes `true`.
- `build_reranker(settings)` still returns `NoopReranker` when the setting is
  false or when the optional `sentence_transformers` import fails; the failure
  is logged (`reranker_unavailable`) and never breaks startup or a request.
- Tests pin the new default, the explicit false override, the import-failure
  no-op, and a fake cross-encoder construction path.
- Docs/rules/README/AGENTS move the item from PLANNED to implemented; the
  optional dependency note stays (no `sentence-transformers`/`torch` in the
  default dependency set; install it to activate the model).

## Non-goals

- No hard dependency on `sentence-transformers`/`torch` in the default image or
  the hermetic suite.
- No retrieval algorithm change: reranking still applies to the top `top_k*3`
  pool when a non-noop reranker is active, and never on the rate filter path.
- No model change (`RERANK_MODEL` stays the same).

## Design

- `config.py`: `RERANK_ENABLED: bool = True`.
- `rerank.py`: `build_reranker` logs `structlog.get_logger().warning(
  "reranker_unavailable", model=settings.RERANK_MODEL,
  error_type=type(exc).__name__)` before returning `NoopReranker`; the import
  remains inside `CrossEncoderReranker.__init__` (no module-level torch).
- `docs/operations.md` settings row updates the default; `docs/retrieval.md`,
  `rules/retrieval.md`, `docs/technologies.md` (model row says enabled by
  default; optional adapter) update. `.env.example` gets no new key (setting
  existed) but the row in `docs/operations.md` changes from `false` to `true`.
- Alternative rejected: add torch to runtime dependencies — image size and build
  time explode and the default suite must stay hermetic; the lazy optional import
  is the approved design.

## Contract

```text
Settings(_env_file=None).RERANK_ENABLED == True
RERANK_ENABLED=false → build_reranker returns NoopReranker
RERANK_ENABLED=true, sentence_transformers missing → NoopReranker + warning
RERANK_ENABLED=true, fake sentence_transformers → CrossEncoderReranker("cross-encoder/mmarco-mMiniLMv2-L12-H384-v1")
RetrievalService with a non-noop reranker → rerank called on top_k*3 pool, top_k result
```

## Tests

- Unit: `test_config.py` default true; `test_rerank.py` explicit false, missing
  import (sys.modules block), fake module constructs; `build_reranker` never
  imports torch at module import.
- Integration: existing `test_reranker_is_applied_when_it_is_not_the_noop` stays
  green; `test_build_reranker_is_a_noop_when_rerank_is_disabled` stays green;
  new test with default settings + missing dependency keeps fused order.
- Maintainability: no module-level sentence_transformers import.
- Docs: `tests/test_docs_links.py` green.

## Verification

Verified 2026-12-29 (Windows, uv, Python 3.14):

- `uv run pytest -q tests/unit/test_rerank.py tests/integration/test_retrieval_service.py tests/unit/test_config.py`
  → `32 passed in 0.16s` (8 new tests in `tests/unit/test_rerank.py`, 12 in
  `tests/integration/test_retrieval_service.py`, 12 in `tests/unit/test_config.py`).
- `uv run ruff check --no-cache src/customs_rag/retrieval/rerank.py tests/unit/test_rerank.py`
  → `All checks passed!`

TDD red state before the `rerank.py` change: `tests/unit/test_rerank.py` gave
`1 failed, 7 passed` — `test_build_reranker_is_noop_with_warning_when_sentence_transformers_is_missing`
saw zero `reranker_unavailable` log entries.

Not verified: real cross-encoder inference (`sentence_transformers` and `torch`
are both absent in this environment, so the default-on setting degrades to
`NoopReranker` + `reranker_unavailable` warning here).

Not run by this change: `uv run pytest -q` and `uv run ruff check --no-cache .`
(sibling workers were editing other files concurrently; the parent/CI owns the
full-suite run).

## Follow-ups

- If retrieval evals show a gain, add an optional dependency group and a
  documented `uv sync --extra rerank` (or Docker build arg) to activate the model
  in the image.
