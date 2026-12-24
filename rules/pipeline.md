# Pipeline rules

What the ingestion pipeline **must** do. Descriptive reference:
`docs/pipeline.md`, `docs/data-flows.md`.

## 1. Stage order is fixed

```
extract -> clean -> normalize -> validate -> reconcile -> chunk -> embed -> index
```

- Every ingestion entry point runs the stages in this order through one
  ingestion service.
- Each stage appends a `StageReport` (`stage`, `ok`, `count_in`, `count_out`,
  `duration_ms`) to the run's `stages` JSONB. A stage reports counts even on
  success with zero rows.
- Reordering, adding or removing a stage is a spec change and updates
  `docs/pipeline.md` and this file in the same change.

## 2. Cleaning is separate from normalization and validation

- Cleaning never invents values and never applies legal logic.
- Cleaning routes each record to `valid`, `quarantined` or `discarded` and
  returns a `CleanReport(valid, quarantined, discarded)`; the counts appear in
  the run report (`quarantined`, `discarded`).
- `quarantined` records are excluded from chunking and embedding; `discarded`
  records are dropped (duplicates by chunk-text hash, empty after cleaning).
- Normalization owns canonical codes and rate kinds; validation owns
  acceptance (`level`, digit codes, prefix chain, rate kind in the enum).
- A missing parent code or a broken prefix chain fails validation of the run;
  it is not a quarantine.

## 3. Reconciliation runs in verify mode

- Against the consolidated snapshot, reconcile asserts and reports (parent
  existence, per-level counts) rather than rewriting values.
- A reconciliation failure fails the run.

## 4. Failure semantics

- Any stage failure marks the run `failed` (with the stage error in `error`)
  and marks the new `dataset_snapshots` row `failed`.
- **A failed run leaves the active snapshot untouched**: its state and its
  chunks remain queryable; the swap never happens until the index stage
  commits.
- The exception is not swallowed as success: the caller receives a failed
  report and the error is logged as a structured event.
- Validation and reconciliation failures are hard failures, not quarantines.

## 5. Snapshot modes and idempotency

- `mode` is `replace` or `append`; `append` is the default for uploads and
  `replace` for a DuckDB snapshot.
- The idempotency key is the SHA-256 of the input artifact: the DuckDB file
  for replace, the uploaded payloads for append.
- Re-running the same SHA in replace mode against the active snapshot returns
  `status="unchanged"` with **zero** embedder calls. It must not write chunks
  or create a new active snapshot.
- Replace writes the new snapshot's documents and chunks, rebuilds
  `corpus_lexicon`, then swaps: the new row becomes `active`, the previous
  active row becomes `superseded` (kept for audit) and its chunks are removed
  in the same transaction. A replace re-embeds every chunk; there is no
  single-row incremental re-embed.
- Append adds documents and chunks to the active snapshot without changing its
  state.
- There is never more than one snapshot in state `active`.

## 6. Embedding

- All embeddings go through the `Embedder` port; batches of
  `EMBEDDING_BATCH_SIZE` (100); `text-embedding-3-small`, dimension
  `EMBEDDING_DIMENSIONS` (1536).
- The real embedder adapter retries rate limits with bounded backoff and
  raises `EmbedderError` after the retries. It never retries a validation
  error or a 4xx other than a rate limit.
- The default test suite uses the deterministic `FakeEmbedder`; it never calls
  a provider.

## 7. Read contract

- The DuckDB snapshot is opened read-only; the snapshot file is never
  modified.
- The expected views and columns are asserted before ingestion (contract
  test); a missing view or column fails closed.
- Tables excluded from the corpus: `nico_proposal*`, `nico_version` and
  amendments, `weighted_tariff_indicator`.
- The GIR and Complementary Rules are extracted from the consolidated LIGIE
  PDF over printed pages 848–854; one chunk per rule; running headers and
  footers stripped; "Transitorios" (page 855 onward) is not extracted.
- When the GIR PDF is absent the GIR stage is skipped with a stage note and the
  run still completes. The PDF is extracted to a temporary directory and never
  written into the repository.

## 8. Run recording

- Every run has an `ingest_runs` row with `mode`, `status`, `stages`,
  `report`, `duration_ms` and `error`.
- `status` transitions: `queued` → `running` → `completed` | `failed`;
  `unchanged` is a terminal outcome.
- The run report (`IngestReport`) carries `run_id`, `status`, `mode`,
  `snapshot_id`, `dataset_version`, `rows`, `chunks`, `quarantined`,
  `discarded`, `duration_ms`, `stages`, `error`.

## 9. Dataset version and provenance

- Every chunk, document and snapshot carries `dataset_version`,
  `ligie_version` and `snapshot_id`; every chunk carries the full metadata
  contract (see `rules/chunking.md`).
- No dataset fact is invented; values come from the snapshot or the source
  document, and the source identity (URL, SHA-256, page/section) is preserved.

## 10. Evidence required

A pipeline change lands with unit tests for the changed stage (including
cleaning routing counts, validation failures, normalization), an integration
test on the in-memory chunk store with the fake embedder (swap, `unchanged`,
failed run leaves active untouched, append), and migration tests when a table
changes. Real-data tests carry the `real_data` marker; Postgres-only tests
carry `postgres`. See `rules/qa.md`.
