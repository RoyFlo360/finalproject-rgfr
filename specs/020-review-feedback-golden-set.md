# 020 — Review decisions feed the golden set (request context + exporter)

- **Status:** Implemented
- **Date:** 2026-12-29
- **Scope:** `alembic/versions/0004_request_log_context.py` (new), `src/customs_rag/classification/repository.py`, `src/customs_rag/classification/fakes.py`, `src/customs_rag/api/routers/classify.py`, `src/customs_rag/api/routers/conversations.py`, `evals/review_feedback.py` (new), `scripts/export_review_cases.py` (new), `tests/evals/test_review_feedback.py` (new), `tests/integration/test_review_feedback.py` (new), `docs/classification.md`, `docs/data-model.md`, `docs/data-flows.md`, `docs/operations.md`, `docs/glossary.md`, `docs/decisions.md`, `rules/data.md`, `README.md`, `AGENTS.md`, `specs/README.md`
- **Supersedes / Superseded by:** — (implements the "review-decision feedback into the golden set" item marked PLANNED)

## Problem

`POST /v1/reviews/{request_id}` stores `review_decisions`, but nothing turns a
reviewed request into a golden-set case. `request_log` stores only
`request_id`/`trace_id`/`status`, so the reviewed request's query text and result
code cannot be recovered — especially for stateless `POST /v1/classify`, which
has no `conversation_messages` row.

## Goals

- Migration `0004_request_log_context` adds nullable `query_text` and
  `result_code` columns to `request_log` (Postgres and SQLite), with clean
  downgrade.
- `record_request(request_id, trace_id, status, *, query_text=None,
  result_code=None)` persists them in both `PostgresClassificationRepository`
  and `FakeClassificationRepository`; `POST /v1/classify` and
  `POST /v1/conversations/{id}/messages` pass the request query (original user
  text) and the chosen result code (`None` when abstained/no_evidence).
- `evals/review_feedback.py`:
  - `collect_review_cases(engine, *, existing_ids=()) -> list[dict]` joins
    `review_decisions` with `request_log`; a case is
    `{"id": "review-<request_id>", "query": ..., "expected_codes": [digits],
    "category": "reviewed"}` where:
    - `accepted` → `final_code` if present else `result_code`;
    - `modified` → `final_code` (requires final_code);
    - `rejected` → `final_code` (requires final_code; a rejection without a
      replacement code is not a positive golden case);
    - skip rows with no query, query shorter than 10 visible characters, or no
      8/10-digit expected code; dedupe against existing golden ids.
  - `merge_review_cases(golden_set_path, cases) -> int` appends cases whose ids
    are not already present and writes the JSON back; returns the number added.
- `scripts/export_review_cases.py` CLI: `--database-url` (default Settings),
  `--output evals/review_candidates.json`, `--merge` (merge into
  `evals/golden_set.json`), prints the exported count; no provider call.
- The `review_decisions` write path is unchanged (same endpoint/schema).

## Non-goals

- No automatic mutation of `evals/golden_set.json` at request time; review
  decisions are exported/merged explicitly by an operator.
- No UI review form.
- No change to the never-logged rule: `request_log.query_text` is a database
  record for review traceability, like `conversation_messages.query_text`, and
  is never logged/exported to Logfire.

## Design

- Migration `0004_request_log_context` (revision id ≤ 32 chars; down
  `0003_conversations`): `op.add_column("request_log", sa.Column("query_text",
  sa.Text(), nullable=True))`, same for `result_code`; downgrade drops both
  columns (use `batch_alter_table` if SQLite needs it).
- `repository.record_request`: the insert writes the new columns; the update
  branch sets them when provided (never clears an existing value when `None`).
- `FakeClassificationRepository` keeps the same signature and exposes
  `get_request_log()` entries with the new fields; existing callers with three
  positional args remain valid.
- Routers: `classify.py` calls `_record(repo, answer.request_id,
  answer.trace_id, answer.status, query_text=body.query,
  result_code=answer.result.code if answer.result else None)`; conversations
  router does the same for the message query.
- Exporter reads rows with SQLAlchemy `text()`; JSON/text code digit helper
  strips non-digits and accepts 8 or 10 digits.
- Alternative rejected: joining `conversation_messages` only — stateless
  `POST /v1/classify` reviews would be unexportable.
- Alternative rejected: a separate feedback table — one migration column pair is
  smaller and `request_log` already owns the per-request context.

## Contract

```text
alembic upgrade head: request_log has query_text text null, result_code text null
POST /v1/classify {"query": "leche en polvo descremada para importar"}
POST /v1/reviews/{request_id} {"reviewer":"ana","decision":"accepted"}
→ evals/review_feedback.collect_review_cases(engine) returns
  [{"id":"review-req_...","query":"leche en polvo descremada para importar",
    "expected_codes":["04021001"],"category":"reviewed"}]

uv run python scripts/export_review_cases.py --output /tmp/cases.json
uv run python scripts/export_review_cases.py --merge   # appends new ids to golden_set.json
```

## Tests

- Integration (`tests/integration/test_review_feedback.py`, SQLite `alembic
  upgrade head`): migration adds columns; `record_request` persists query/result;
  accepted/modified/rejected export rules; skip short query/no code; merge
  dedupes by id; downgrade up/down migration test covers 0004.
- Unit (`tests/evals/test_review_feedback.py`): digit normalisation; pure case
  shaping with fabricated rows; existing golden ids preserved.
- Security: query text is not logged by the exporter; CLI prints counts only.
- Contract: existing review endpoint shape unchanged.

## Verification

Verified 2026-12-29 (Windows, uv, Python 3.14):

- `uv run pytest -q tests/integration/test_review_feedback.py tests/evals/test_review_feedback.py tests/integration/test_migrations.py tests/integration/test_reviews_trace_chunks_api.py tests/integration/test_conversations_api.py`
  → `54 passed, 3 warnings in 3.37s` (15 tests in
  `tests/integration/test_review_feedback.py`, 21 tests in
  `tests/evals/test_review_feedback.py`; parametrized cases included).
- `uv run pytest -q tests/integration/test_review_feedback.py tests/evals/test_review_feedback.py tests/integration/test_migrations.py tests/integration/test_migrations_0002.py tests/integration/test_reviews_trace_chunks_api.py tests/integration/test_conversations_api.py tests/integration/test_classify_api.py tests/integration/test_conversation_ordering.py tests/evals/test_golden_set.py`
  → `82 passed, 4 skipped` across the wider targeted set (4 `@postgres`
  skipped: no `TEST_DATABASE_URL`). `test_migrations_0002.py` pinned
  `LATEST_REVISION = "0003_conversations"` and was updated to resolve the head
  dynamically (same as `test_migrations.py`), since migration 0004 is the new
  head.
- `uv run ruff check --no-cache alembic/versions/0004_request_log_context.py src/customs_rag/classification/repository.py src/customs_rag/classification/fakes.py src/customs_rag/api/routers/classify.py src/customs_rag/api/routers/conversations.py evals/review_feedback.py scripts/export_review_cases.py tests/integration/test_review_feedback.py tests/evals/test_review_feedback.py tests/integration/__init__.py tests/evals/__init__.py tests/integration/test_migrations_0002.py`
  → `All checks passed!`
- CLI smoke on a temp SQLite DB (`alembic upgrade head`, two reviewed requests):
  `uv run python scripts/export_review_cases.py --database-url sqlite:///... --output <tmp>/cases.json`
  → `{"exported": 2, "merge": false, "merged": 0, "already_in_golden_set": 86}`
  and the summary contained no query text; `--merge` was not run against the
  real `evals/golden_set.json` (only `tmp_path` copies in tests).
- TDD red state before implementation: `ModuleNotFoundError: No module named
  'evals.review_feedback'` for both new test modules.

Not verified: a real Postgres run of migration `0004_request_log_context`
(SQLite upgrade → downgrade to `0003_conversations` → upgrade head covers both
revisions; `@postgres` tests remain opt-in). Not run by this change:
`uv run pytest -q` and `uv run ruff check --no-cache .` (sibling workers were
editing other files concurrently; the parent/CI owns the full-suite run).

Note: `tests/integration/__init__.py` and `tests/evals/__init__.py` package
markers were added so the two mandated `test_review_feedback.py` files do not
collide at collection (pytest import-file-mismatch with only `tests/__init__.py`).

## Follow-ups

- Operator runbook note: review accepted/modified cases periodically, then merge
  the reviewed cases into the golden set.
