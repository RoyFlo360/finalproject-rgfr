# Migration from reference projects

What this repository takes from its two read-only reference projects, how the
copy is handled, and every deviation from upstream. Attribution lives in
`NOTICE` (root) and is reproduced below.

Implementation note (2026-12-24): the corpus pipeline was written in
`src/customs_rag/corpus/` following the `arancel-mx` schema facts recorded
below, with `NOTICE` carrying the attribution; no upstream module was copied
verbatim, so the target column names the equivalent local module.

## From `arancel-mx` (Apache-2.0)

Location of the reference: `../arancel-mx` (read-only; its `AGENTS.md` is not
project law). The reference ships the customs data product: the DuckDB
snapshot, its parsers and its normalization/reconciliation code.

### Mechanism

- **Copy the code in and modify it as needed — `arancel-mx` is not a
  dependency.**
- Attribution: `NOTICE` in the repo root reproduces the `arancel-mx` notice
  (Apache-2.0, Copyright 2026 jccontrerasg08-cpu) and states that parsers,
  normalization and reconciliation code are copied and modified from it.
- Every deviation from upstream is recorded in the "Deviations" section below.

### Inventory to copy (spec 002)

| Upstream module (reference repo) | Target | Role |
| --- | --- | --- |
| `parsers/workbooks`, `parsers/profiles`, `parsers/nom_annex`, `parsers/decrees`, `parsers/documents`, `parsers/legal_operations`, `parsers/legal_tariff_operations` | extractors behind the `Extractor` port in the corpus module | source-specific parsing |
| `domain/normalization` | normalize stage | code and rate canonicalization |
| `pipeline/hierarchy` | validate and reconcile stages | hierarchy integrity checks |
| reconciliation modules | reconcile stage (verify mode) | field-level and NICO inheritance checks |
| DuckDB schema constants | read contract (below) | column names and views |

### DuckDB read contract (snapshot `dataset_version = 2026.12.23.r0001`)

Read-only open of `arancel_mx.duckdb` (next to `manifest.json`,
`official-sources.tar.gz`, `SHA256SUMS`). The snapshot facts (verified
2026-12-24):

- `arancel_mx` view: 26,648 rows, 44 columns. Columns include `record_id`,
  `record_version`, `is_current`, `code`, `formatted_code`, `level`, `hs2`,
  `hs4`, `hs6`, `fraccion8`, `nico2`, `nico10`, `name`, `description`,
  `unit_code`, `unit_name`, `igi_text`, `igi_kind`, `igi_value`, `ige_text`,
  `ige_kind`, `ige_value`, `ligie_version`, `dataset_version`, `record_hash`,
  `validity_basis`, dates, `primary_source_document_id`,
  `primary_source_authority`, `primary_source_url`,
  `source_document_ids_json`. Levels: `hs2` 97, `hs4` 1,235, `hs6` 5,619,
  `fraccion8` 8,183, `nico10` 11,514.
- `arancel_mx_national_notes`: 266 rows, 73 chapters. Columns:
  `national_note_id`, `chapter`, `scope_type`, `scope_value`,
  `applicability_basis`, `note_number`, `national_note_version_id`, `text`,
  `effective_from`, `effective_to`, `source_document_id`.
- `arancel_mx_nom_requirements`: 3,305 rows. Columns: `nom_requirement_id`,
  `fraction8`, `numeral`, `numeral_meaning`, `section`, `nom`, `scope`,
  `nico_json`, `annex_page`, `source_document_id`. Numerals: 1
  `import_noms` (656), 2 `import_noms_without_exemption` (2), 3
  `commercial_information_noms` (2,642), 4 `export_noms` (5).
- `source_document`: 11 rows. Columns: `source_document_id`, `authority`,
  `publication_venue`, `title`, `source_url`, `media_type`, `sha256`,
  `local_path`, `published_at`, `effective_from`, `effective_to`,
  `observed_at`, `retrieved_at`.
- Excluded from the corpus: `nico_proposal*`, `nico_version` and amendments,
  `weighted_tariff_indicator`.

A contract test asserts the expected views and columns exist before
ingestion; a missing column fails closed.

### GIR and Complementary Rules

The GIR and Reglas Complementarias are **not** in the DuckDB. They are in
`official-sources.tar.gz` → `official-sources/ligie-consolidated.pdf` (894
pages, Última Reforma DOF 29-12-2025). The GIR parser reads printed pages
**848–854**:

- GIR 1–6 on printed pages 848–849;
- Reglas Complementarias 1ª–10ª from printed page 850 through 854;
- "Transitorios" begins at printed page 855 (not extracted).

One chunk per rule (`GIR-1`..`GIR-6`, `RC-1`..`RC-10`), running headers and
footers stripped, printed page numbers kept. The PDF is extracted to a
temporary directory for reading and never written into the repository.

### Licensing

- `arancel-mx` code is Apache-2.0 (verified). Its `TERMS.md` covers the data;
  the data snapshot is consumed read-only and its documents retain their own
  legal status.
- `NOTICE` ships at M1 (root file) and carries the copied-code attribution.

### Deviations from upstream

- `src/customs_rag/corpus/adapters/extract_duckdb.py` reads the snapshot views
directly (`arancel_mx`, `arancel_mx_national_notes`,
`arancel_mx_nom_requirements`, `source_document`) with the column contract of
this document; it does not reuse the upstream `parsers/*` modules.
- `src/customs_rag/corpus/normalization.py` implements the code formatting and
rate-kind mapping rules described here (e.g. `04021001` → `0402.10.01`; decimal
values only for `ad_valorem` and `exento`).
- `src/customs_rag/corpus/gir_parser.py` extracts GIR 1–6 and Reglas
Complementarias 1ª–10ª from printed pages 848–854 of the consolidated PDF,
stripping running headers/footers.
- `src/customs_rag/corpus/chunking.py` chunks every level (`hs2`..`nico10`) with
the ancestor path in text; rates stay in metadata only.
- `replace_chunks` deletes incoming deterministic document ids before inserting
so a new dataset version owns its documents; `create_snapshot` upserts by id.
See `AGENTS.md` §7 gotchas 7–11.

## From `master_ai_engineering_lidr`

Location of the reference: `../master_ai_engineering_lidr` (read-only). A prior
RAG project by the same author. **Patterns are adapted; no code is copied at
M1.**

### Patterns adopted (not code)

- modular layout with routers → services → core, lazy `lru_cache` dependency
  factories in one composition root, `dependency_overrides` in tests;
- `/v1/health` liveness and `/v1/health/ready` readiness; probes per service
  in compose; entrypoint migrations;
- domain exceptions mapped in routers; `response_model` law;
- structlog structured logging; per-request trace events; usage ledger cost
  accounting; idempotency key; runtime toggles read from Redis with Settings
  as default; exact + semantic cache (Redis stack, `log_only` calibration);
  bounded retries and timeouts;
- guardrails (input, retrieval, output) and the never-logged list;
- rules/docs/specs layout and `tests/test_docs_links.py`;
- golden-dataset eval CLI, smoke script, container boundary test;
- chunking strategies catalogue (the comparison strategies), RRF fusion (k=60),
  cross-encoder reranker default
  `cross-encoder/mmarco-mMiniLMv2-L12-H384-v1`, query reformulator fallback
  pattern (`source="fallback"`, capped confidence).

### Nothing copied verbatim

No Python module in `src/customs_rag/` is copied code from the legacy project;
patterns (dependent factories, probes, RRF, fallback reformulation,
`tests/test_docs_links.py`) were re-implemented to this repo's ports and
schemas. `NOTICE` records that no legacy code was copied.

### Deviations from the legacy design

- UI is a vanilla ES-module JS client in the browser, replacing Streamlit
  (legacy used Streamlit as an HTTP-only client).
- LLM provider: DeepSeek flash primary with `gpt-6-luna` fallback (legacy
  used different models); `instructor` stays optional because native
  structured output is used.
- Embeddings: OpenAI `text-embedding-3-small` (1536 dims), same as legacy.
- Ports and adapters are explicit in `corpus`, `retrieval` and
  `classification`; the legacy project had layer packages without Protocols.
- Corpus is Mexican tariff hierarchy + national notes + NOM requirements + GIR
  rules; the legacy corpus was a different domain.
- Rates live in chunk metadata only (option B) and rate questions use a JSONB
  filter path; the legacy design had no rates.
- Domain-scope gate; 10-character query minimum; chat persistence in Postgres
  (legacy had none of these).
- Observability stays structlog + Pydantic Logfire as in legacy; no Sentry,
  Langfuse, OpenTelemetry or Prometheus.

## Root files and attribution

| File | Content |
| --- | --- |
| `NOTICE` | this project, `arancel-mx` attribution (reproduced upstream notice), data statement, reference-patterns note, dependencies |
| `LICENSE` | Apache-2.0 |

Any new copied file must be listed in this document and attributed in `NOTICE`
in the same change.
