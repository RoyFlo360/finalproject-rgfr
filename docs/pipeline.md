# Ingestion pipeline

The eight-stage pipeline that turns a snapshot or uploaded files into the
Postgres corpus. Entry points are `POST /v1/ingest`, `scripts/ingest_snapshot.py`
and the optional startup task (`AUTO_INGEST_ON_START`). Implemented in
`src/customs_rag/corpus/service.py` (`IngestionService`); the run, stage and
chunk contracts are in `src/customs_rag/corpus/schemas.py`. The reference run
(2026-12-24) produced 30,235 chunks, all embedded; evidence is in
`specs/002-corpus-ingestion.md`.

## Stage order

```
1 extract -> 2 clean -> 3 normalize -> 4 validate -> 5 reconcile -> 6 chunk -> 7 embed -> 8 index
```

The order is fixed. A stage receives the previous stage's output; a stage that
fails fails the run. Each stage appends a `StageReport`
(`stage`, `ok`, `count_in`, `count_out`, `duration_ms`) to the run's `stages`
list, which the API and the Admin Panel render as the numbered progress
display.

## Stages

### 1. extract

- Reads the DuckDB snapshot: the `arancel_mx` view (26,648 rows across levels
  `hs2` 97, `hs4` 1,235, `hs6` 5,619, `fraccion8` 8,183, `nico10` 11,514),
  `arancel_mx_national_notes` (266 rows), `arancel_mx_nom_requirements`
  (3,305 rows) and `source_document` (11 rows).
- Reads the GIR and Complementary Rules from the consolidated LIGIE PDF (see
  "GIR extraction" below).
- Reads uploaded files through format extractors keyed by extension: CSV, PDF,
  HTML, DOCX, JSON, TXT (and XLSX where present).
- Every extracted record keeps its source identity: document id, URL, SHA-256
  and page, sheet or row.
- Excluded tables: `nico_proposal*`, `nico_version` and amendments,
  `weighted_tariff_indicator`. They are not corpus.

### 2. clean

Cleaning sits between extraction and normalization and never invents values or
applies legal logic. It:

- strips control characters and collapses whitespace;
- replaces an empty description with a fallback that keeps the code;
- drops exact duplicate chunk texts by their content hash;
- routes every record to one of three outcomes:

| Route | Meaning | Effect |
| --- | --- | --- |
| `valid` | usable record | continues to normalize |
| `quarantined` | kept but excluded from the index | counted in the run report, not chunked |
| `discarded` | dropped (duplicate, empty after cleaning) | counted in the run report |

The report exposes `CleanReport(valid, quarantined, discarded)`; the run
report carries `quarantined` and `discarded` totals.

### 3. normalize

- `formatted_code` is produced with the `arancel-mx` code formatting rules
  (e.g. `04021001` → `0402.10.01`).
- Rate kinds are mapped to the `RateKind` set: `ad_valorem`, `exento`,
  `prohibida`, `especifica`, `compuesta`, `desconocida`.
- Decimal rate values are kept only for `ad_valorem` and `exento`; every other
  kind stores `null`.

### 4. validate

- Level is one of `hs2`, `hs4`, `hs6`, `fraccion8`, `nico10`.
- Codes are digits only.
- Prefix chain holds: `hs2 = code[:2]`, `hs4 = code[:4]` when the code has at
  least 4 digits, `hs6 = code[:6]`, `fraccion8 = code[:8]`, `nico10 = code[:10]`.
- `igi_kind` is in the allowed rate-kind set.
- A missing parent code fails the run.

### 5. reconcile

Runs in verify mode against the consolidated snapshot: it asserts and reports
rather than rewriting. Every non-`hs2` node's parent must exist in the
snapshot; per-level counts are reported on the run. A failure fails the run.

### 6. chunk

- Tariff nodes, national notes, NOM requirements and GIR rules use the
  `hierarchical_structural` strategy (all levels, ancestor path in the text,
  rates in metadata only).
- Uploaded documents use the generic chunker (`recursive`) with page/section
  metadata.
- Chunk ids and metadata follow the contract in `docs/chunking.md`.

### 7. embed

- Chunk texts are embedded through the `Embedder` port in batches of
  `EMBEDDING_BATCH_SIZE` (default 100) with `text-embedding-3-small`
  (`EMBEDDING_DIMENSIONS` 1536).
- The OpenAI adapter retries rate limits with bounded backoff (1 s, 2 s, 4 s)
  and raises `EmbedderError` after the retries.

### 8. index

- Documents and chunks are written in a transaction; the snapshot's
  `documents`, `chunks` and `dataset_snapshots` rows are committed together.
- `corpus_lexicon` is rebuilt for the snapshot so the scope gate can use it.
- The swap: the new snapshot becomes `active`, the previous active row becomes
  `superseded` (kept for audit; its chunks are replaced by the swap).

## Replace vs append

| Mode | Trigger | Idempotency key | Effect |
| --- | --- | --- | --- |
| `replace` | a full DuckDB snapshot upload, or the startup task | SHA-256 of the DuckDB file | all chunks re-embedded; new snapshot row; active snapshot swapped |
| `append` | uploaded documents (or explicit `mode=append`) | SHA-256 of the uploaded payloads | documents and chunks added to the active snapshot without changing its state |

- There is no incremental single-row re-embedding: a replace re-embeds all
  chunks (about 26.6k for the reference snapshot).
- Re-running the same snapshot SHA in replace mode returns
  `status="unchanged"` with zero embedder calls.

## Idempotency and run lifecycle

- `ingest_runs.status`: `queued` → `running` → `completed` | `failed`;
  `unchanged` is reported as a terminal no-op outcome.
- The ingest report (`IngestReport`) carries `run_id`, `status`, `mode`,
  `snapshot_id`, `dataset_version`, `rows`, `chunks`, `quarantined`,
  `discarded`, `duration_ms`, `stages[]` and `error`.
- A failed run leaves the active snapshot untouched: its row is marked
  `failed`, the previously active snapshot and chunks remain queryable, and the
  error is recorded on the run.

## Upload rules

- Allowed extensions from `INGEST_ALLOWED_EXTENSIONS` (default
  `.duckdb,.csv,.pdf,.html,.htm,.docx,.json,.txt`), case-insensitive.
- Size cap per file from `INGEST_MAX_FILE_MB` (default 200 MB).
- Harness checks: filename sanitisation (no path traversal), zip-bomb guard,
  extension allow-list, never trusting the client-declared type. See
  `rules/security.md`.

## GIR extraction

The Reglas Generales de Interpretación and Reglas Complementarias live only in
the consolidated LIGIE PDF (`official-sources/ligie-consolidated.pdf`, inside
`official-sources.tar.gz` next to the snapshot), not in DuckDB.

- Read printed pages **848–854**; page numbers reported are the printed ones.
- One rule per item: GIR 1–6 (`GIR-1`..`GIR-6`, printed pages 848–849) and
  Complementary Rules 1–10 (`RC-1`..`RC-10`, printed pages 850–854).
- Strip running headers and footers ("LEY DE LOS IMPUESTOS...", "CÁMARA DE
  DIPUTADOS...", "Secretaría General", "Secretaría de Servicios
  Parlamentarios", "Última Reforma DOF 29-12-2025", `N de 894`).
- "Transitorios" begins at printed page 855 and is not extracted.
- The PDF is extracted to a temporary directory for reading, never written into
  the repository. When the tarball or PDF is absent the GIR stage is skipped
  with a stage note and the run still completes.

## Failure semantics

- Any stage failure marks the new snapshot `failed` and the run `failed`, with
  the stage error in the report and the structured log.
- The active snapshot is never modified on failure.
- Validation and reconciliation failures are hard failures (not quarantines):
  quarantined rows are reported and excluded, while a broken hierarchy chain
  fails the run.

## What exists today

Implemented (spec 002): the pipeline in `src/customs_rag/corpus/service.py`, its
adapters (`src/customs_rag/corpus/adapters/extract_duckdb.py`, `gir_parser.py`,
`chunking.py`, `normalization.py`, `src/customs_rag/corpus/adapters/embedder_openai.py`,
`src/customs_rag/corpus/adapters/store_postgres.py`), the ingest routes in
`src/customs_rag/api/routers/ingest.py`, the snapshot route in
`src/customs_rag/api/routers/snapshot.py` and `scripts/ingest_snapshot.py`.
Upload extraction supports PDF, HTML, DOCX, XLSX and JSON/TXT (`_extract_text`
in the service).
