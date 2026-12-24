# Data rules

What any code that reads the snapshot or writes corpus tables **must** do.
Descriptive reference: `docs/data-model.md`, `docs/migration.md`.

## 1. The snapshot is read-only

- The DuckDB file (`arancel_mx.duckdb` under `SNAPSHOT_PATH`, default
  `../arancel-mx/data`) is opened read-only and never modified.
- A missing view or required column fails closed: a contract test asserts the
  expected views and columns before ingestion, and the extractor raises
  `ValidationFailedError` when one is absent.
- The snapshot file's SHA-256 is the idempotency key; never infer the version
  from the path.

## 2. DuckDB read contract

Views to read:

- `arancel_mx` — 26,648 rows, 44 columns. Required columns include
  `record_id`, `record_version`, `is_current`, `code`, `formatted_code`,
  `level`, `hs2`, `hs4`, `hs6`, `fraccion8`, `nico2`, `nico10`, `name`,
  `description`, `unit_code`, `unit_name`, `igi_text`, `igi_kind`, `igi_value`,
  `ige_text`, `ige_kind`, `ige_value`, `ligie_version`, `dataset_version`,
  `record_hash`, `validity_basis`, validity dates,
  `primary_source_document_id`, `primary_source_authority`,
  `primary_source_url`, `source_document_ids_json`. Levels and expected counts:
  `hs2` 97, `hs4` 1,235, `hs6` 5,619, `fraccion8` 8,183, `nico10` 11,514.
- `arancel_mx_national_notes` — 266 rows, 73 chapters, columns
  `national_note_id`, `chapter`, `scope_type`, `scope_value`,
  `applicability_basis`, `note_number`, `national_note_version_id`, `text`,
  `effective_from`, `effective_to`, `source_document_id`.
- `arancel_mx_nom_requirements` — 3,305 rows, columns `nom_requirement_id`,
  `fraction8`, `numeral`, `numeral_meaning`, `section`, `nom`, `scope`,
  `nico_json`, `annex_page`, `source_document_id`.
- `source_document` — 11 rows, columns `source_document_id`, `authority`,
  `publication_venue`, `title`, `source_url`, `media_type`, `sha256`,
  `local_path`, `published_at`, `effective_from`, `effective_to`,
  `observed_at`, `retrieved_at`.

Excluded tables (never ingested): `nico_proposal*`, `nico_version` and
amendments, `weighted_tariff_indicator`. The GIR and Complementary Rules are
read from the consolidated LIGIE PDF (printed pages 848–854), not DuckDB.

## 3. No invented facts

- Every field stored from the snapshot or a source document is copied from the
  source; missing values are null, never guessed or defaulted to a legal
  value.
- Description text is verbatim (trimmed); code formatting follows the known
  rules; rates are copied as text and mapped to the `RateKind` enum.
- No LLM output is ever written to the corpus tables.
- Tests that select expected codes or counts must read the real snapshot
  (marker `real_data`) or a fixture that mirrors it; do not hardcode invented
  facts.

## 4. dataset_version and provenance

- Every snapshot, document and chunk carries `dataset_version`,
  `ligie_version` and `snapshot_id`; every chunk also carries `record_id`,
  `record_hash` and the source fields (`source_document_id`,
  `source_authority`, `source_title`, `source_url`, `source_sha256`, `page`,
  `section`).
- Validity: `effective_from`, `effective_to`, `rate_effective_from`,
  `rate_effective_to`, `validity_basis`.
- The response `dataset_version`, `ligie_version` and every `Citation` field
  come from the chunk metadata; a citation without its provenance is a
  defect.

## 5. Tables and ownership

- `dataset_snapshots`, `documents`, `chunks`, `corpus_lexicon`, `ingest_runs`
  are owned by the corpus module; `conversations`, `conversation_messages`,
  `review_decisions`, `trace_events`, `request_log` by the classification and
  observability modules. A module writes only its own tables; cross-module
  reads go through a public port or repository.
- `chunks.document_id` is a foreign key to `documents.id` with ON DELETE
  CASCADE; `conversation_messages.conversation_id` is a foreign key to
  `conversations.id` with ON DELETE CASCADE.
- At most one `dataset_snapshots` row is `active`; a superseded row is kept
  for audit; a failed row is kept as `failed`.

## 6. Vector and full-text indexes

- `chunks.embedding` is `vector(1536)` nullable, operator `<=>` (cosine
  distance).
- HNSW index on `embedding` with `vector_cosine_ops`, `m=16`,
  `ef_construction=128`; query-time `ef_search` from `HNSW_EF_SEARCH`
  (default 40) via `SET LOCAL`.
- `content_tsv` is a generated tsvector column
  `to_tsvector('spanish', coalesce(text,''))`; GIN index on it.
- GIN index on `metadata` (JSONB).
- `vector`, the HNSW index and the GIN indexes are created on Postgres only;
  the migration guards that DDL so SQLite migration tests stay green.
- Do not add a second vector index or change the operator without a spec and a
  migration; an index change is a schema change.

## 7. Metadata contract

- Every chunk's `metadata` must contain every key in
  `REQUIRED_CHUNK_METADATA_KEYS`
  (`src/customs_rag/corpus/schemas.py`); a contract test asserts the full set.
- Keys are added to the tuple only with a spec change, a backfill of existing
  chunks and a docs update (`docs/data-model.md`).
- JSONB filters read metadata keys by their exact names
  (`metadata->>'igi_kind'`, `metadata->>'snapshot_id'`, etc.).

## 8. Migrations

- One revision per schema change; `alembic upgrade head` and `downgrade` must
  pass on a temporary SQLite database in the suite.
- Migrations are hand-written SQL (no autogenerate) for the vector and JSONB
  tables.
- A migration never edits or deletes snapshot rows; it at most adds columns,
  tables or indexes.

## 9. Validation before writing

- Level in `hs2`, `hs4`, `hs6`, `fraccion8`, `nico10`; digits-only codes;
  prefix chain holds; `igi_kind` in the `RateKind` set; a missing parent code
  fails the run.
- Decimal rate values are stored only for `ad_valorem` and `exento`; other
  kinds store null.
- A failed validation never writes chunks; see `rules/pipeline.md`.

## 10. Evidence

Data changes land with contract tests (views/columns), `real_data` tests for
the extract counts and GIR pages, and `postgres` tests for migrations and
vector/lexical queries. See `rules/testing.md`.
