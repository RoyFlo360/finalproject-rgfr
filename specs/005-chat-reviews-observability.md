# 005 — Chat persistence, reviews, trace, ingestion/review endpoints (M10–M11)

- **Status:** Implemented
- **Date:** 2026-12-24
- **Scope:** `src/customs_rag/api/routers/{conversations,reviews,trace,chunks}.py`, `src/customs_rag/classification/repository.py`, `alembic/versions/0003_conversations_reviews_traces.py`, `src/customs_rag/observability/**`
- **Supersedes / Superseded by:** —

**Note on the migration revision id:** the file is
`alembic/versions/0003_conversations_reviews_traces.py` but the revision id is
`0003_conversations`. The original 33-character id exceeded Alembic's
`varchar(32)` `version_num` column and failed on real Postgres; it was shortened.

## Contract

```
POST /v1/conversations → 201 {"id": "conv_<ulid>", "created_at": "...", "name": "DD/MM/YYYY HH:MM"}
GET  /v1/conversations?days=7 → {"conversations": [{"id","name","created_at","message_count"}], "days": 7}
GET  /v1/conversations/{id} → 200 {"id","created_at","name","message_count","messages":[{id, role, created_at, query_text, request_id, classification_status, confidence_score, result_code, result_description, answer_json}]} | 404
POST /v1/conversations/{id}/messages {"query": "...", "idempotency_key": null} → 200 {"user_message": {...}, "assistant_message": {...}, "answer": ClassificationResponse} | 404 | 422 (query_too_short / out_of_scope: nothing persisted)
POST /v1/reviews/{request_id} {"reviewer": "str", "decision": "accepted|rejected|modified", "final_code": "04021001"? , "comment": "?"} → 200 {"request_id","reviewer","decision","final_code","comment","reviewed_at"} | 404 unknown request_id | 422
GET  /v1/trace/{trace_id} → 200 {"trace_id","events":[{stage, at, data}]} | 404
GET  /v1/chunks/{chunk_id} → 200 {"chunk_id","document_id","text","token_count","metadata"} | 404
POST /v1/ingest (multipart: files[] + form mode=replace|append) → 202 {"run_id","status":"queued"} ; GET /v1/ingest/{id} → IngestReport ; GET /v1/ingest?limit=20 → {"runs":[...]}
GET  /v1/snapshot → snapshot summary | 404
```

Rules (plan §4.15): `conversations(id text pk 'conv_<ulid>', created_at timestamptz
default now(), updated_at, title text null, message_count int default 0)` index
`(created_at DESC)`; `conversation_messages(id text pk 'msg_<ulid>',
conversation_id FK ON DELETE CASCADE, created_at, role user|assistant,
query_text text, request_id text null, classification_status text null,
confidence_score int null (0-100), result_code text null, result_description
text null, answer_json jsonb null)` index `(conversation_id, created_at)`.
`review_decisions(request_id text pk, reviewer text, decision text,
final_code text null, comment text null, reviewed_at timestamptz)`.
`trace_events(id bigserial pk, trace_id text, request_id text, stage text,
data jsonb, created_at timestamptz)` index `(trace_id)`; `request_log(request_id
text pk, trace_id text, status text, created_at timestamptz)` so
`POST /v1/reviews/{request_id}` can 404 unknown ids.

Name format `DD/MM/YYYY HH:MM` server-formatted from `created_at` (no seconds).
Refused requests (422) are NOT persisted. `POST /v1/classify` stays stateless
(no conversation id) but still writes `trace_events`. Failed message stores
nothing.

Observability (`observability/`):
- `events.py`: `emit(stage, **fields)` structlog event + trace sink.
- `trace_sink.py`: `TraceSink` protocol `record(trace_id, request_id, stage,
  data)`; `PostgresTraceSink`, `NoopTraceSink`, `FakeTraceSink(list)`.
- `POST /v1/classify` stages recorded: `scope_gate`, `reformulate`, `retrieve`,
  `rerank`, `generate`, `guard`. Query text never logged; `chars`, `query_hash`.
- `request_id`/`trace_id` from middleware state; echoed in body.

## Tests

- Integration (fake store): CRUD shapes, 404 unknown conversation, 422 not
  persisted, name formatting, days window (8-day-old excluded), message_count
  increments, review 200/404/422, trace 200/404, chunks 404.
- Security: SQL injection in ids; no stack traces; extra="forbid".
- Contract: OpenAPI declares all routes above.

## Verification

Verified on 2026-12-24 (commit `62c205b`): Python 3.14.3, uv 0.12.10, local
Postgres 16.2 + pgvector 0.6.2 at `127.0.0.1:55432`.

| Command | Result |
| --- | --- |
| `uv run ruff check .` | All checks passed! |
| `uv run pytest -q` | 498 passed, 7 skipped (opt-in only: 4 `@postgres` in `tests/integration/test_migrations_0002.py`, 1 `@postgres` in `tests/integration/test_postgres_store.py`, 2 `@ui`) |
| `TEST_DATABASE_URL=postgresql+psycopg://postgres@127.0.0.1:55432/customs_test uv run pytest -q -m postgres` | 5 passed |
| `uv run pytest -q -m smoke` | 8 passed |
| `uv run alembic upgrade head` (local `customs` database) | `0001_baseline` → `0002_corpus` → `0003_conversations` applied; 11 tables |
| `uv run python scripts/check_contract.py` | OK: all 11 UI-consumed routes are declared in the OpenAPI schema. |
| `uv run python scripts/e2e_no_llm.py` | 22 checks passed, 0 failed |

E2E without chat-LLM calls (`FakeLLMClient`, real OpenAI query embeddings, real
Postgres corpus): conversation creation and messages persisted through
`POST /v1/conversations/{id}/messages`; a refused message (422) was not
persisted; `POST /v1/reviews/{request_id}` returned 200; `GET /v1/trace/{id}`
returned the recorded events; `GET /v1/ingest` returned the ingestion history.

Deviations fixed after the real-Postgres run:

- Revision id `0003_conversations` (file `alembic/versions/0003_conversations_reviews_traces.py`);
  the longer id failed on Postgres.
- `get_trace` in `src/customs_rag/classification/repository.py` reads
  `trace_events` directly instead of joining `request_log`, so a refused
  request (no `request_log` row) is still traceable.
- Unhandled errors are logged with the exception type only.

Not verified: real `docker compose up` (Docker Desktop fails to start on this
host); a GitHub Actions run; live chat-LLM provider calls (the user runs those
via the UI).
