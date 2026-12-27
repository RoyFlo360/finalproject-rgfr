# 010 — Conversation message ordering: user before assistant in each exchange

- **Status:** Implemented
- **Date:** 2026-12-27
- **Scope:** `src/customs_rag/classification/repository.py`, `src/customs_rag/classification/fakes.py`, `tests/integration/test_conversation_ordering.py`, `docs/data-flows.md`, `docs/data-model.md`, `docs/decisions.md`, `specs/README.md`, `AGENTS.md`
- **Supersedes / Superseded by:** — (clarifies the "ordered messages" contract of plan §4.15)

## Problem

In the web UI a fresh consult («OnePlus 13») rendered as a user bubble with
the notice «Sin respuesta registrada para esta consulta.» even though the
assistant row existed in Postgres with a full `answer_json` (abstained, 59 %).

`PostgresClassificationRepository.add_exchange` writes the user and assistant
messages with the **same `created_at`** (one `datetime.now(UTC)` value), and
`get_conversation` orders by `created_at ASC, id ASC` where ids are random
`msg_<uuid4 hex>`. When the assistant's random id sorts before the user's, the
API returns `[assistant, user]`; the UI's `buildExchanges` pairs each user with
the next assistant, so the trailing user is left without an assistant and
renders «Sin respuesta registrada». Observed on the live stack 2026-12-27,
conversation `conv_227cd439f92c45ac`:
`msg_00da31b9874542f3` (assistant) and `msg_fcb0f8ee396f45f2` (user) share
`created_at = 2026-12-27 15:14:00.722199+00` and the assistant id sorts first.

## Goals

- `GET /v1/conversations/{id}` always returns messages in exchange order:
  the user message immediately followed by its assistant message.
- Existing stored rows (same timestamp, wrong id order) are returned in the
  correct order after the fix, with no data migration.
- New exchanges store distinct timestamps (assistant 1 µs after user) so the
  order is deterministic even without the tie-break.
- The in-memory `FakeClassificationRepository` mirrors the timestamp rule.

## Non-goals

- No schema change, no Alembic migration.
- No UI-only workaround in `buildExchanges`; the API contract says «ordered
  messages» and the fix belongs in the repository ordering.

## Design

- `PostgresClassificationRepository.get_conversation` orders by
  `created_at ASC, CASE role WHEN 'user' THEN 0 ELSE 1 END, id ASC` so a
  shared timestamp always places the user message before its assistant.
- `PostgresClassificationRepository.add_exchange` sets the assistant
  `created_at` to `now + timedelta(microseconds=1)` (user at `now`), keeping
  `created_at ASC` sufficient on its own for new rows.
- `FakeClassificationRepository.add_exchange` mirrors the 1 µs assistant offset.
- Alternative rejected: order by `id` after timestamp (current broken
  tie-break); alternative rejected: add a `seq` column (migration for a bug
  fix, unnecessary).

## Contract

```
GET /v1/conversations/{id}
→ messages: [... {role:"user", created_at:t}, {role:"assistant", created_at:t+1µs}, ...]
```

No endpoint, status code or schema change.

## Tests

- New hermetic test `tests/integration/test_conversation_ordering.py`
  (SQLite via `alembic upgrade head` on a temp file, no Postgres needed):
  - rows inserted with the same `created_at` where the assistant id sorts
    before the user id are returned `[user, assistant]`;
  - `add_exchange` stores the assistant timestamp one microsecond after the
    user's, and `get_conversation` returns `[user, assistant]`.
- Existing `tests/integration/test_conversations_api.py` stays green.

## Verification

Run 2026-12-27 on Windows, Python 3.14.3:

- `uv run pytest -q tests/integration/test_conversation_ordering.py` →
  `2 passed` (red before the fix: 3 failed; the SQL-source guard was dropped
  because `_iso` uses `timespec="seconds"` and the response string cannot show
  the 1 µs offset — the DB-level assertion replaced it).
- `uv run pytest -q tests/integration/test_conversations_api.py tests/integration/test_conversation_ordering.py`
  → `10 passed`.
- `uv run pytest -q` → full suite green (see the change report).
- Live check against the rebuilt API: `GET /v1/conversations/conv_227cd439f92c45ac`
  returns the 15:14 exchange as `[user «OnePlus 13», assistant abstained 59 %]`
  instead of `[assistant, user]`.

Not verified: `@postgres` suite (skipped — no `TEST_DATABASE_URL` on this host).

## Follow-ups

- Existing conversation rows keep their old timestamps; the SQL tie-break
  fixes their order without rewriting data.
