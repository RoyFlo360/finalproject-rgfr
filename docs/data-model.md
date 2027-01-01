# Data model

The Postgres + pgvector schema (migrations `0002_corpus` and
`0003_conversations`), the chunk metadata contract, and the provenance fields.
All tables described here exist in
`alembic/versions/0002_corpus.py` and
`alembic/versions/0003_conversations_reviews_traces.py` (revision
`0003_conversations`) and are populated by the ingestion pipeline; the
contracts are pinned in `src/customs_rag/corpus/schemas.py` and
`src/customs_rag/classification/schemas.py`.

## Declarative bases

- `Base` in `src/customs_rag/shared/database.py` — portable tables that compile
  on SQLite as well as Postgres.
- `RagBase` (`src/customs_rag/corpus/models.py`) — Postgres-only tables that use
  `Vector` and `JSONB`, migrations are hand-written SQL with
  Postgres-only DDL guarded so SQLite tests keep running.

`chunks.embedding` is `vector(1536)` (pgvector), nullable so a chunk can be
indexed before or without an embedding. Operator `<=>` (cosine distance).

## Migrations

| Revision | File | Contents |
| --- | --- | --- |
| `0001_baseline` | `alembic/versions/0001_baseline.py` | empty |
| `0002_corpus` | `alembic/versions/0002_corpus.py` | `dataset_snapshots`, `documents`, `chunks`, `corpus_lexicon`, `ingest_runs`; extension `vector`, HNSW index, GIN indexes on Postgres only |
| `0003_conversations` | `alembic/versions/0003_conversations_reviews_traces.py` | `conversations`, `conversation_messages`, `review_decisions`, `trace_events`, `request_log` (revision id shortened from the 33-character file name) |
| `0004_request_log_context` | `alembic/versions/0004_request_log_context.py` | `request_log.query_text`, `request_log.result_code` (nullable, spec 020) |

`alembic upgrade head` on local Postgres 16.2 + pgvector 0.6.2 creates 11 tables
with `chunks.embedding` `vector`, `chunks.content_tsv` `tsvector` generated, and
the HNSW + GIN indexes.

## Corpus tables (`0002_corpus`)

### `dataset_snapshots`

One row per ingested snapshot version. The `state` column is a small state
machine: a new row starts `active` on swap, the previous active row becomes
`superseded` (kept for audit), a failed run leaves its row `failed`.
`PostgresChunkStore.create_snapshot` upserts by `id` (`ON CONFLICT (id) DO
UPDATE`): `IngestionService` writes a placeholder row and re-creates the same id
at index time, and a plain insert raised `UniqueViolation` on real Postgres.
On replace, the new snapshot takes ownership of the deterministic document ids:
`replace_chunks` deletes the incoming document ids before re-inserting, so
`doc_node_<code>` rows point at the new snapshot instead of being skipped by
`ON CONFLICT DO NOTHING`. Both behaviours are enforced by
`tests/integration/test_postgres_store.py`.

| Column | Type | Notes |
| --- | --- | --- |
| `id` | text pk | deterministic id per ingest |
| `dataset_version` | text | e.g. `2026.12.23.r0001` |
| `schema_version` | text | from the snapshot manifest |
| `effective_as_of` | date | from the snapshot manifest |
| `sha256` | text | SHA-256 of the DuckDB file (or uploaded payload set) — idempotency key |
| `source_path` | text | where the snapshot was read from |
| `state` | text | `CHECK (state IN ('active','superseded','failed'))`; at most one `active` |
| `manifest` | jsonb | snapshot manifest, e.g. counts |
| `rows_count` | int | tariff node rows |
| `chunks_count` | int | chunks loaded for the snapshot |
| `created_at` | timestamptz | |
| `activated_at` | timestamptz | when the row became active |

### `documents`

One row per source document (a tariff node, a national note, a NOM
requirement, the GIR document, an uploaded file).

| Column | Type | Notes |
| --- | --- | --- |
| `id` | text pk | `doc_node_<code>`, `doc_note_<chapter>_<note_number>`, `doc_nom_<first 12 of nom_requirement_id>`, `doc_gir`, `doc_upload_<first 12 of sha256>` |
| `snapshot_id` | text FK → `dataset_snapshots.id` | |
| `kind` | text | `tariff_node`, `national_note`, `nom_requirement`, `gir_rule`, `uploaded_doc` |
| `title` | text | human-readable title |
| `source_document_id` | text | from the snapshot `source_document` table |
| `source_url` | text | |
| `source_sha256` | text | SHA-256 of the source file |
| `authority` | text | issuing authority |
| `metadata` | jsonb | document-level metadata |
| `created_at` | timestamptz | |

### `chunks`

| Column | Type | Notes |
| --- | --- | --- |
| `id` | text pk | see chunk ids in `docs/chunking.md` |
| `document_id` | text FK → `documents.id` ON DELETE CASCADE | |
| `text` | text | chunk text (no rates; see `docs/chunking.md`) |
| `token_count` | int | tiktoken `cl100k_base` token count |
| `metadata` | jsonb | chunk metadata contract below; GIN-indexed |
| `chunk_hash` | text | SHA-256 of the normalized chunk text |
| `embedding` | `vector(1536)` NULL | OpenAI `text-embedding-3-small` |
| `content_tsv` | tsvector generated | `to_tsvector('spanish', coalesce(text,''))`; GIN-indexed |
| `created_at` | timestamptz | |

Indexes (Postgres only):

- HNSW: `chunks_embedding_hnsw ON chunks USING hnsw (embedding vector_cosine_ops) WITH (m=16, ef_construction=128)`. Query-time `ef_search` is set per query from `HNSW_EF_SEARCH` (default 40).
- GIN on `metadata` (JSONB containment filters).
- GIN on `content_tsv` (Spanish full-text search).

### `corpus_lexicon`

The token set used by the deterministic scope gate for product grounding.
Rebuilt on every snapshot swap. One row per token.

| Column | Type | Notes |
| --- | --- | --- |
| `token` | text pk | folded (lower-case, accent-stripped), length ≥ 4, non-stopword |
| `snapshot_id` | text | snapshot the token came from |

Tokens are taken from `arancel_mx` descriptions, national notes and NOM scopes.

### `ingest_runs`

| Column | Type | Notes |
| --- | --- | --- |
| `id` | text pk | run identifier |
| `snapshot_id` | text | snapshot the run wrote to (nullable until known) |
| `mode` | text | `replace` or `append` |
| `status` | text | `queued`, `running`, `completed`, `failed`, `unchanged` |
| `stages` | jsonb | list of `{stage, ok, count_in, count_out, duration_ms}` |
| `report` | jsonb | run report (rows, chunks, quarantined, discarded, times) |
| `error` | text | first fatal error, if failed |
| `created_at` | timestamptz | |
| `started_at` | timestamptz | |
| `finished_at` | timestamptz | |
| `duration_ms` | int | |

## Chunk metadata contract

Every chunk's `metadata` JSONB must contain every key in
`REQUIRED_CHUNK_METADATA_KEYS` (`src/customs_rag/corpus/schemas.py`). The
contract test asserts the full set on every kind of chunk.

| Key | Meaning |
| --- | --- |
| `chunk_id` | the chunk id (same as the row primary key) |
| `document_id` | the owning document id |
| `kind` | `tariff_node`, `national_note`, `nom_requirement`, `gir_rule`, `uploaded_doc` |
| `strategy` | `hierarchical_structural` (nodes, notes, NOM, GIR) or `recursive` (uploads) |
| `level` | `hs2`, `hs4`, `hs6`, `fraccion8`, `nico10`, or null for non-node chunks |
| `code` | digits-only code (`04021001`, `0402`, `04`) or null |
| `formatted_code` | display form (`0402.10.01`) or null |
| `description` | the snapshot description verbatim (trimmed) |
| `parent_path` | ancestor chain of the node: list of `{level, code, description}` |
| `igi_text`, `igi_kind`, `igi_value` | IGI rate as text, kind and decimal value; `igi_value` is non-null only for `ad_valorem` and `exento` |
| `ige_text`, `ige_kind`, `ige_value` | IGE rate, same rules |
| `unit_code`, `unit_name` | tariff unit (e.g. `Kg`) |
| `ligie_version` | e.g. `LIGIE-2022` |
| `dataset_version` | e.g. `2026.12.23.r0001` |
| `record_id` | source record id (`arancel_mx.record_id`) or null |
| `record_hash` | source record hash or null |
| `source_document_id` | id in the snapshot `source_document` table or synthetic |
| `source_authority` | issuing authority |
| `source_url` | source URL |
| `source_sha256` | SHA-256 of the source file |
| `source_title` | source document title |
| `page` | printed page number or null |
| `section` | section or chapter marker or null |
| `effective_from`, `effective_to` | validity dates of the record |
| `rate_effective_from`, `rate_effective_to` | validity dates of the rate |
| `validity_basis` | e.g. `legal` |
| `chunk_hash` | SHA-256 of the normalized chunk text (same as the column) |
| `snapshot_id` | the snapshot the chunk belongs to |

`RateKind` is one of `ad_valorem`, `exento`, `prohibida`, `especifica`,
`compuesta`, `desconocida`.

## Provenance fields

Citations and chunks carry the provenance chain back to the source:

- snapshot: `dataset_version`, `ligie_version`, `snapshot_id`, `record_id`,
  `record_hash`;
- document: `source_document_id`, `source_authority`, `source_title`,
  `source_url`, `source_sha256`;
- location: `page`, `section`;
- validity: `effective_from`, `effective_to`, `rate_effective_from`,
  `rate_effective_to`, `validity_basis`.

The answer contract repeats these on every `Citation`
(`src/customs_rag/classification/schemas.py`): `citation_id`, `chunk_id`,
`kind`, `label`, `code`, `level`, `record_id`, `record_hash`,
`dataset_version`, `source_document_id`, `source_authority`, `source_title`,
`source_url`, `source_sha256`, `page`, `section`.

## Chat, review, trace and request tables (`0003`)

### `conversations`

| Column | Type | Notes |
| --- | --- | --- |
| `id` | text pk | `conv_<ulid>` |
| `created_at` | timestamptz default now() | index `(created_at DESC)` |
| `updated_at` | timestamptz | |
| `title` | text null | derived from the first consult |
| `message_count` | int default 0 | maintained in the same transaction as the messages |

`name` returned by the API is server-formatted `DD/MM/YYYY HH:MM` from
`created_at` (no seconds). No soft delete in v1.

### `conversation_messages`

| Column | Type | Notes |
| --- | --- | --- |
| `id` | text pk | `msg_<ulid>` |
| `conversation_id` | text FK → `conversations.id` ON DELETE CASCADE | index `(conversation_id, created_at)` |
| `created_at` | timestamptz | user at `now`, assistant at `now` + 1 µs (spec 010) |
| `role` | text | `user` or `assistant` |
| `query_text` | text | the user's query (needed to replay the chat; still redacted in logs) |
| `request_id` | text null | links to the classification answer and `trace_events` |
| `classification_status` | text null | `answered`, `abstained`, `no_evidence` |
| `confidence_score` | int null | 0–100, the UI chip |
| `result_code` | text null | |
| `result_description` | text null | |
| `answer_json` | jsonb null | the stored classification response for replay |

Messages are read with `ORDER BY created_at ASC, CASE role WHEN 'user' THEN 0 ELSE 1 END, id ASC`
(`PostgresClassificationRepository.get_conversation`), so a user message always
precedes its assistant message even when both share one timestamp.

### `review_decisions`

| Column | Type | Notes |
| --- | --- | --- |
| `request_id` | text pk | |
| `reviewer` | text | |
| `decision` | text | `accepted`, `rejected`, `modified` |
| `final_code` | text null | |
| `comment` | text null | |
| `reviewed_at` | timestamptz | |

Feeds the golden set.

### `trace_events`

| Column | Type | Notes |
| --- | --- | --- |
| `id` | bigserial pk | |
| `trace_id` | text | index `(trace_id)` |
| `request_id` | text | |
| `stage` | text | `scope_gate`, `cache`, `reformulate`, `retrieve`, `rerank`, `generate`, `guard` |
| `data` | jsonb | stage data: counts, decisions, latency, model, tokens — never query text |
| `created_at` | timestamptz | |

### `request_log`

| Column | Type | Notes |
| --- | --- | --- |
| `request_id` | text pk | |
| `trace_id` | text | |
| `status` | text | classification status |
| `query_text` | text null | original query text for review feedback (spec 020); never logged |
| `result_code` | text null | chosen result code, null when abstained / no_evidence |
| `created_at` | timestamptz | |

`POST /v1/reviews/{request_id}` returns 404 when the id is absent from this
table. The migration `0004_request_log_context` adds nullable `query_text` and
`result_code` so a review decision can be exported into a golden-set case
(`evals/review_feedback.py`, `scripts/export_review_cases.py`, spec 020).

## Query-time read patterns

- Active snapshot: `dataset_snapshots` where `state = 'active'`.
- Vector search: `chunks` joined to `documents` of the active snapshot, where
  `embedding IS NOT NULL`, ordered by `embedding <=> query_vector`.
- Lexical search: `content_tsv` against the OR of the query's Spanish lexemes
  (`tsvector_to_array(to_tsvector('spanish', :q))` joined with ` | ` into
  `to_tsquery`), ranked by `ts_rank_cd`.
- Metadata filter (e.g. by level or code): `metadata @> :filter` (GIN).
- Rate filter path: JSONB fields `metadata->>'igi_kind'`,
  `metadata->>'ige_kind'`, numeric `(metadata->>'igi_value')::float` bounds.
  See `docs/retrieval.md`.

## SQLite in tests

The default suite runs on SQLite with portable tables only. The vector,
lexical and corpus tables are exercised by `@postgres` tests against a real
`TEST_DATABASE_URL` (pgvector/pgvector:pg16).
