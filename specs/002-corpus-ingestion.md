# 002 — Corpus ingestion: extract → clean → normalize → validate → reconcile → chunk → embed → index (M2–M5)

- **Status:** Implemented
- **Date:** 2026-12-24
- **Scope:** `src/customs_rag/corpus/**`, `alembic/versions/0002_corpus.py`, `scripts/ingest_snapshot.py`, `src/customs_rag/shared/**`, `prompts/**`, `tests/` (corpus, real-data)
- **Supersedes / Superseded by:** —

## Problem

The DuckDB snapshot (`../arancel-mx/data/arancel_mx.duckdb`, dataset_version
`2026.12.23.r0001`), national notes, NOM requirements and GIR rules must become
a searchable Postgres + pgvector corpus with full citation metadata, idempotent
runs, and replace/append semantics. No ingestion exists yet.

## Goals

- A single `IngestionService.run(...)` executes the 8 pipeline stages in order
  and returns an `IngestReport`; each stage reports counts and duration.
- Reads the DuckDB snapshot (`arancel_mx`, `arancel_mx_national_notes`,
  `arancel_mx_nom_requirements`, `source_document`), the GIR/complementary rules
  from `official-sources/ligie-consolidated.pdf` (pages 848–855), and uploaded
  files (CSV/PDF/HTML/DOCX/JSON/TXT) via extractors.
- Chunks follow the contract of `plan.md` §4.4 (all levels, ancestor path,
  rates in metadata only) with deterministic chunk ids.
- Embeddings: OpenAI `text-embedding-3-small` (1536), batches of 100, through
  the `Embedder` port (real adapter + deterministic fake).
- Idempotency: SHA-256 of the artifact; re-running the same snapshot returns
  `status="unchanged"` and embeds nothing.
- Replace swaps snapshots transactionally (new active, old superseded); a
  failed run leaves the active snapshot untouched.
- Corpus lexicon (`corpus_lexicon` table) rebuilt on snapshot swap for the
  scope gate.

## Non-goals

- No retrieval or generation here (spec 003/004).
- No `nico_proposal*`, `nico_version`, `weighted_tariff_indicator` (excluded by
  plan §9.1).
- No incremental "one row changed" re-embedding; replace re-embeds all chunks.

## Verified data facts (probed 2026-12-24)

- `arancel_mx` 26,648 rows: hs2 97, hs4 1235, hs6 5619, fraccion8 8183,
  nico10 11514. 44 columns.
- `arancel_mx_national_notes` 266 rows, 73 chapters, columns:
  `national_note_id, chapter, scope_type, scope_value, applicability_basis,
  note_number, national_note_version_id, text, effective_from, effective_to,
  source_document_id`.
- `arancel_mx_nom_requirements` 3,305 rows, columns: `nom_requirement_id,
  fraction8, numeral, numeral_meaning, section, nom, scope, nico_json,
  annex_page, source_document_id`. Numerals: 1 import_noms (656), 2
  import_noms_without_exemption (2), 3 commercial_information_noms (2642),
  4 export_noms (5).
- `source_document` 11 rows: `source_document_id, authority, publication_venue,
  title, source_url, media_type, sha256, local_path, published_at,
  effective_from, effective_to, observed_at, retrieved_at`.
- `04021001`: description "Leche en polvo o en pastillas.", unit Kg, IGI 45
  ad_valorem, IGE Ex. exento; no null `primary_source_url`/`primary_source_document_id`.
- GIR text: PDF pages 848–849 (printed 848–849) contain "I. Reglas Generales."
  rules `1.`–`6.` starting page 848; "II. Reglas Complementarias." starts
  printed page 850 with `1ª`–`10ª` through printed page 854; "Transitorios"
  starts printed page 855. Extract one chunk per GIR (`GIR-1`..`GIR-6`) and per
  complementary rule (`RC-1`..`RC-10`), strip running headers ("LEY DE LOS
  IMPUESTOS...", "CÁMARA DE DIPUTADOS...", "Secretaría General", "Secretaría de
  Servicios Parlamentarios", "Última Reforma DOF 29-12-2025", "N de 894").

## Design

### Schema (migration 0002, Postgres; `RagBase` for vector tables)

- `dataset_snapshots(id text pk, dataset_version text, schema_version text,
  effective_as_of date, sha256 text, source_path text, state text
  CHECK(active|superseded|failed), manifest jsonb, rows_count int,
  chunks_count int, created_at timestamptz, activated_at timestamptz)`
- `documents(id text pk, snapshot_id text FK, kind text, title text,
  source_document_id text, source_url text, source_sha256 text, authority text,
  metadata jsonb, created_at timestamptz)`
- `chunks(id text pk, document_id text FK→documents ON DELETE CASCADE,
  text text, token_count int, metadata jsonb, chunk_hash text,
  embedding vector(1536) NULL, content_tsv tsvector, created_at timestamptz)`
  - `content_tsv` generated: `to_tsvector('spanish', coalesce(text,''))`
  - HNSW: `CREATE INDEX chunks_embedding_hnsw ON chunks USING hnsw (embedding vector_cosine_ops) WITH (m=16, ef_construction=128)`
  - GIN: `metadata`, `content_tsv`
- `corpus_lexicon(token text pk, snapshot_id text)`
- `ingest_runs(id text pk, snapshot_id text, mode text, status text, stages jsonb,
  report jsonb, error text, created_at, started_at, finished_at, duration_ms int)`

Deterministic ids:
- node chunk: `chunk_node_<code>`; document `doc_node_<code>`
- national note: `chunk_note_<chapter>_<note_number>`; doc `doc_note_<chapter>_<note_number>`
- NOM: `chunk_nom_<nom_requirement_id[:12]>`; doc `doc_nom_<nom_requirement_id[:12]>`
- GIR: `chunk_gir_<n>`; complementary `chunk_rc_<n>`; doc `doc_gir`
- uploaded doc: `chunk_doc_<sha256[:12]>_<n>`; doc `doc_upload_<sha256[:12]>`

### Ports (`corpus/ports.py`)

```python
class Embedder(Protocol):
    name: str          # e.g. "fake-1536" | "text-embedding-3-small"
    dims: int          # 1536
    def embed(self, texts: list[str]) -> list[list[float]]: ...

class ChunkStore(Protocol):
    def replace_chunks(self, snapshot_id: str, documents: list[DocumentDraft],
                       chunks: list[ChunkDraft]) -> None: ...
    def append_chunks(self, documents: list[DocumentDraft], chunks: list[ChunkDraft]) -> None: ...
    def active_snapshot(self) -> SnapshotInfo | None: ...
    def swap_active(self, snapshot_id: str) -> None: ...
    def snapshot_by_sha(self, sha256: str) -> SnapshotInfo | None: ...
    def set_run(self, run_id: str, **fields) -> None: ...
```

Real adapters in `corpus/adapters/`: `embedder_openai.py`, `store_postgres.py`,
extractors (`extract_duckdb.py`, `extract_pdf.py`, `extract_csv.py`,
`extract_html.py`, `extract_docx.py`, `extract_json.py`, `extract_txt.py`),
`gir_parser.py`. Fakes in `corpus/fakes.py`.

### Chunk text (hierarchical_structural)

Tariff node (all levels): ancestor path lines + own line + unit:
```
Capítulo 04: Leche y productos lácteos; huevos de ave; miel natural; ...
Partida 04.02: Leche y nata (crema), concentradas o con adición de azúcar...
Subpartida 0402.10: En polvo, gránulos o demás formas sólidas, con un contenido...
Fracción 0402.10.01: Leche en polvo o en pastillas.
Unidad: Kg
```
Labels: hs2 `Capítulo`, hs4 `Partida`, hs6 `Subpartida`, fraccion8 `Fracción`,
nico10 `NICO` (preceded by the fraccion8 line). Only levels in the node's
ancestor chain are emitted. **No rates in text.** Description text is the
snapshot description verbatim (trimmed).

Chunk metadata (JSONB) mandatory keys: `chunk_id, document_id, kind, strategy,
level, code, formatted_code, description, parent_path, igi_text, igi_kind,
igi_value, ige_text, ige_kind, ige_value, unit_code, unit_name, ligie_version,
dataset_version, record_id, record_hash, source_document_id, source_authority,
source_url, source_sha256, source_title, page, section, effective_from,
effective_to, rate_effective_from, rate_effective_to, validity_basis,
chunk_hash, snapshot_id`. (`kind`: `tariff_node|national_note|nom_requirement|
gir_rule|uploaded_doc`.)

Note chunk text: `Nota nacional del Capítulo 04, nota 1: <text>`.
NOM chunk text: `Requisito NOM para la fracción 0402.10.01 — NOM-222-SCFI/SAGARPA-2018 (numeral 1, import_noms), alcance: <scope>, Anexo 2.4.1 p. 481`.
GIR chunk text: `Regla General Interpretativa 6 — <text>` / `Regla Complementaria 10ª — <text>`.

### Pipeline (`corpus/service.py`)

```python
class IngestionService:
    def __init__(self, store: ChunkStore, embedder: Embedder, *, snapshot_dir: Path | None): ...
    def run_snapshot(self, source: Path, *, mode: Literal["replace","append"]="replace",
                     manifest_path: Path | None = None) -> IngestReport: ...
    def run_upload(self, files: list[UploadedFile], *, mode="append") -> IngestReport: ...
```
Stages: extract → clean → normalize → validate → reconcile → chunk → embed →
index, each recorded in `stages` (`[{"stage","ok","count_in","count_out","duration_ms"}]`).
Clean routing: `CleanReport(valid, quarantined, discarded)`.
- clean: strip control chars, collapse whitespace, fallback for empty
  description (keep code), drop exact duplicate chunk text hashes.
- normalize: `formatted_code` via arancel rules; rate kinds mapped; decimal
  rate values kept only for `ad_valorem|exento` (else null).
- validate: level ∈ {hs2,hs4,hs6,fraccion8,nico10}; code digits; prefix chain
  (`hs2=code[:2]`, `hs4=code[:4]` if len≥4 …); `igi_kind` in allowed enum;
  a missing parent code fails validation of the run.
- reconcile (verify mode): every non-hs2 node's parent exists in the snapshot;
  counts reported. A failure fails the run (active snapshot untouched).
- chunk, embed (batch 100), index (transactional).

Idempotency: SHA-256 of the DuckDB file (replace) or of the uploaded payloads
(append); if an active snapshot has the same SHA and mode=replace →
`status="unchanged"`, zero chunks embedded.

GIR parser: `parse_gir_rules(pdf_path) -> list[GirRule]` reading printed pages
848–855; page numbers reported are the printed ones (848-based).

### Settings additions (`shared/config.py`)

`SNAPSHOT_PATH: str = "../arancel-mx/data"`, `EMBEDDING_MODEL: str =
"text-embedding-3-small"`, `EMBEDDING_BATCH_SIZE: int = 100`,
`EMBEDDING_DIMENSIONS: int = 1536`, `INGEST_MAX_FILE_MB: int = 200`,
`INGEST_ALLOWED_EXTENSIONS: str = ".duckdb,.csv,.pdf,.html,.htm,.docx,.json,.txt"`,
`AUTO_INGEST_ON_START: bool = False`, `LLM_FAKE: bool = False`,
`LLM_PRIMARY_MODEL: str = "deepseek/deepseek-flash"`,
`LLM_FALLBACK_MODEL: str = "gpt-6-luna"`, `LLM_TIMEOUT_SECONDS: float = 60`,
`LLM_MAX_OUTPUT_TOKENS: int = 2000`, `RERANK_ENABLED: bool = False`,
`RERANK_MODEL: str = "cross-encoder/mmarco-mMiniLMv2-L12-H384-v1"`,
`ABSTENTION_THRESHOLD: float = 0.70`, `SCOPE_GATE_ENABLED: bool = True`,
`SCOPE_GATE_CLASSIFIER_ENABLED: bool = True`, `CACHE_ENABLED: bool = True`,
`SEMANTIC_CACHE_THRESHOLD: float = 0.92`, `MIN_QUERY_CHARS: int = 10`,
`MAX_QUERY_CHARS: int = 2000`, `RETRIEVAL_TOP_K: int = 8`,
`RRF_K: int = 60`, `IDEMPOTENCY_CACHE_SIZE: int = 256`,
`PRICE_DEEPSEEK_FLASH_IN: float = 0.15`, `PRICE_DEEPSEEK_FLASH_OUT: float = 0.60`,
`PRICE_GPT_6_LUNA_IN: float = 0.10`, `PRICE_GPT_6_LUNA_OUT: float = 0.50`,
`PRICE_GPT_6_LUNA_CACHED_IN: float = 0.01`, `PRICE_EMBEDDING_PER_M: float = 0.02`.

### Prompts (`prompts/`)

`prompts/scope_gate/v1/{system,user}.j2`, `prompts/query_reformulation/v1/{system,user}.j2`,
`prompts/classification/v1/{system,user}.j2`. Rendered by
`shared/prompt_loader.py` (`render(use_case, version, role, **ctx)`, Jinja2
`StrictUndefined`, cached templates, lazy). `PROMPT_VERSION = "classify-v1"` for
the classification use case.

## Contract

```
POST /v1/ingest   (multipart files + form mode=replace|append)
→ 201 {"run_id", "status": "queued|running|completed|failed|unchanged", "mode", ...}
GET  /v1/ingest/{id} → IngestReport
GET  /v1/ingest?limit=20 → {"runs": [IngestRunSummary]}
GET  /v1/snapshot → {"dataset_version","schema_version","effective_as_of","rows","notes","nom","gir","state","sha256","chunks","created_at"} | 404
```
`IngestReport`: `run_id, status, mode, snapshot_id|null, dataset_version|null,
rows, chunks, quarantined, discarded, duration_ms, stages[]`.

## Tests

- Unit: chunk text builder per level; metadata contract keys on every chunk;
  RRF not here; GIR parser (real PDF, `@real_data` marker); cleaning routes;
  normalization (formatted_code, rate kinds); validation failures; fake embedder
  determinism.
- Real data (`@real_data`): DuckDB extract counts (26648/266/3305/11), GIR ≥16
  rules with pages 848–855, hierarchy validation passes, chunk count == 26648 +
  266 + 3305 + 16.
- Integration (`@postgres`): migration 0002 up/down; replace swaps active;
  idempotent `unchanged`; failed run leaves active untouched; append adds.
- Contract: metadata keys present for every chunk kind.

### Test doubles (pinned names)

`src/customs_rag/corpus/fakes.py`:
- `FakeEmbedder(dims: int = 1536, name: str = "fake-1536")` — deterministic:
  same text → same vector (hash-seeded unit vector); records `calls: list[int]`
  (batch sizes) and `texts_embedded: int`.
- `InMemoryChunkStore()` — implements every `ChunkStore` method in memory;
  `snapshots`, `documents`, `chunks` dicts inspectable; enforces nothing about
  Postgres.

### Composition root (pinned)

`corpus/service.py`: `IngestionService(store: ChunkStore, embedder: Embedder, *, settings: Settings)`
with `run_snapshot(source: Path, *, mode="replace", manifest_path=None) -> IngestReport`
and `run_upload(files: list[UploadedFile], *, mode="append") -> IngestReport`.
`corpus/chunking.py`: `build_node_chunks(...)`, `chunk_text(...)` pure helpers.
`corpus/gir_parser.py`: `parse_gir_rules(pdf_path: Path) -> list[GirRule]`
(`GirRule(kind="gir"|"rc", number: int, text: str, page: int, label: str)`).
`corpus/adapters/store_postgres.py`: `PostgresChunkStore(engine: Engine)`.
`corpus/adapters/embedder_openai.py`: `OpenAIEmbedder(api_key, model, dims, batch_size)`.
`corpus/models.py`: `RagBase` + ORM models for `dataset_snapshots`, `documents`,
`chunks`, `ingest_runs`, `corpus_lexicon`.

## Verification

Verified on 2026-12-24 (commit `62c205b`): Python 3.14.3, uv 0.12.10, local
Postgres 16.2 + pgvector 0.6.2 at `127.0.0.1:55432` (no Docker on this host;
see `docs/operations.md`).

| Command | Result |
| --- | --- |
| `uv run ruff check .` | All checks passed! |
| `uv run pytest -q` | 498 passed, 7 skipped (opt-in only: 4 `@postgres` in `tests/integration/test_migrations_0002.py`, 1 `@postgres` in `tests/integration/test_postgres_store.py`, 2 `@ui`) |
| `TEST_DATABASE_URL=postgresql+psycopg://postgres@127.0.0.1:55432/customs_test uv run pytest -q -m postgres` | 5 passed |
| `uv run pytest -q -m smoke` | 8 passed |
| `uv run alembic upgrade head` (local `customs` database) | `0001_baseline` → `0002_corpus` → `0003_conversations` applied; 11 tables; pgvector 0.6.2; `chunks.embedding` `vector`, `content_tsv` `tsvector` generated, HNSW + GIN indexes |
| `uv run python scripts/ingest_snapshot.py --mode replace` | status `completed`, `duration_ms` 394289 |

Real ingestion (OpenAI `text-embedding-3-small`, authorized by the user):

- 30,235 chunks: `tariff_node` 26,648, `nom_requirement` 3,305,
  `national_note` 266, `gir_rule` 16; all 30,235 embedded.
- Snapshot `snap_8a81439ca5ef` state `active`, `dataset_version`
  `2026.12.23.r0001`, rows 26,648; `corpus_lexicon` 11,943 tokens.
- Stages: extract 30,235, clean 30,235, normalize/validate/reconcile 26,648 each,
  chunk 30,235, embed 30,235 (123,952 ms), index 30,220 documents (261,494 ms).
- E2E without chat-LLM calls (`uv run python scripts/e2e_no_llm.py`): 22 checks
  passed, 0 failed; `FakeLLMClient` 11 calls (zero chat-provider cost), real
  OpenAI embeddings for query vectors; `/v1/snapshot` counts and `/v1/chunks`
  matched the corpus.

Deviations from the original design fixed after the real-corpus run:

- `PostgresChunkStore.create_snapshot` upserts (`ON CONFLICT (id) DO UPDATE`):
  the service writes a placeholder snapshot and re-creates the same id at index
  time. Enforced by `tests/integration/test_postgres_store.py`.
- `replace_chunks` deletes the incoming deterministic document ids before
  re-inserting, so a new dataset version owns its `doc_node_<code>` documents.
  Enforced by `tests/integration/test_postgres_store.py`.
- Service factories in `src/customs_rag/shared/dependencies.py` are process
  singletons (`lru_cache`-style): otherwise every request rebuilt the services
  and the idempotency and scope-classifier caches were useless.
- Unhandled errors log the exception type only (never the message text).

Not verified: real `docker compose up` (Docker Desktop fails to start on this
host; compose is validated with `docker compose config --quiet` and
`tests/test_docker_setup.py`); a GitHub Actions run; live chat-LLM provider
calls (the user runs those via the UI).

## Follow-ups

- Approximate `nn` tuning after evals (spec 008).
