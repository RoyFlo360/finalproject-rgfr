# Chunking

How corpus text is split, what the chunk contract requires, and which strategy
applies to which source. Implemented in `src/customs_rag/corpus/chunking.py`
(`build_node_chunks`, `build_note_chunks`, `build_nom_chunks`,
`build_gir_chunks`, `build_upload_chunks`, `build_documents`) against the
contract in `src/customs_rag/corpus/schemas.py` (`REQUIRED_CHUNK_METADATA_KEYS`,
`ChunkDraft`, `ChunkKind`).

## Principal strategy: `hierarchical_structural`

The tariff hierarchy is the corpus's backbone. One chunk is produced per
hierarchy node, at **every level** (`hs2`, `hs4`, `hs6`, `fraccion8`,
`nico10`), with its ancestor path in the text.

Why all levels: 11,393 of 26,648 descriptions are under 25 characters and many
are "Las demás." / "Los demás.". The discriminative text lives on the coarse
levels (chapter, heading), and customs reasoning walks the tree. Leaf-only
chunking would under-retrieve.

### Chunk text format

A tariff-node chunk lists the ancestor path lines, then the node's own line,
then the unit:

```
Capítulo 04: Leche y productos lácteos; huevos de ave; miel natural; ...
Partida 04.02: Leche y nata (crema), concentradas o con adición de azúcar ...
Subpartida 0402.10: En polvo, gránulos o demás formas sólidas, con un contenido ...
Fracción 0402.10.01: Leche en polvo o en pastillas.
Unidad: Kg
```

- Labels: `Capítulo` (hs2), `Partida` (hs4), `Subpartida` (hs6), `Fracción`
  (fraccion8), `NICO` (nico10). A nico10 line is preceded by its fraccion8
  line.
- Only levels in the node's ancestor chain are emitted (an `hs4` node shows
  `Capítulo` and `Partida`).
- Description text is the snapshot description verbatim (trimmed).
- A `nico10` chunk includes the `Fracción` line before `NICO`.

Other chunk kinds use a fixed sentence template:

| Kind | Text template |
| --- | --- |
| `national_note` | `Nota nacional del Capítulo 04, nota 1: <text>` |
| `nom_requirement` | `Requisito NOM para la fracción 0402.10.01 — NOM-222-SCFI/SAGARPA-2018 (numeral 1, import_noms), alcance: <scope>, Anexo 2.4.1 p. 481` |
| `gir_rule` | `Regla General Interpretativa 6 — <text>` or `Regla Complementaria 10ª — <text>` |

## Rates are never embedded

Rates (IGI, IGE) live in chunk metadata only. The embedded text carries path,
description and unit. Reasons:

- a rate change would otherwise require re-embedding every affected chunk;
- the current rate is resolved from the chosen chunk's metadata at answer time
  with `rate_effective_from` / `rate_effective_to`;
- rate questions use the structured JSONB filter path (`docs/retrieval.md`),
  not semantic similarity.

Unit is included in the text; IGI and IGE are not.

## Chunk metadata (mandatory)

Every chunk's `metadata` JSONB must contain every key of
`REQUIRED_CHUNK_METADATA_KEYS` in `src/customs_rag/corpus/schemas.py`. The
full meaning of each key is in `docs/data-model.md` ("Chunk metadata
contract"):

`chunk_id`, `document_id`, `kind`, `strategy`, `level`, `code`,
`formatted_code`, `description`, `parent_path`, `igi_text`, `igi_kind`,
`igi_value`, `ige_text`, `ige_kind`, `ige_value`, `unit_code`, `unit_name`,
`ligie_version`, `dataset_version`, `record_id`, `record_hash`,
`source_document_id`, `source_authority`, `source_url`, `source_sha256`,
`source_title`, `page`, `section`, `effective_from`, `effective_to`,
`rate_effective_from`, `rate_effective_to`, `validity_basis`, `chunk_hash`,
`snapshot_id`.

`contract` tests assert the complete key set on every chunk kind.

## Chunk ids (deterministic)

Ids are derived from stable source keys so a re-run replaces the same row
rather than duplicating it.

| Kind | Chunk id | Document id |
| --- | --- | --- |
| tariff node | `chunk_node_<code>` | `doc_node_<code>` |
| national note | `chunk_note_<chapter>_<note_number>` | `doc_note_<chapter>_<note_number>` |
| NOM requirement | `chunk_nom_<first 12 chars of nom_requirement_id>` | `doc_nom_<first 12 chars>` |
| GIR | `chunk_gir_<n>` | `doc_gir` |
| Complementary rule | `chunk_rc_<n>` | `doc_gir` |
| uploaded doc | `chunk_doc_<first 12 chars of sha256>_<n>` | `doc_upload_<first 12 chars of sha256>` |

## Chunk hash and token count

- `chunk_hash` is the SHA-256 hex digest of the normalized chunk text.
- `token_count` uses `tiktoken` with the `cl100k_base` encoding.
- Duplicate chunk texts by hash are dropped in the clean stage before chunking.

## Strategy per source

| Source | Strategy | Notes |
| --- | --- | --- |
| DuckDB tariff nodes, national notes, NOM requirements, GIR rules | `hierarchical_structural` | one chunk per node or rule |
| uploaded documents (PDF, DOCX, HTML, CSV, JSON, TXT, XLSX) | `recursive` (generic chunker) | page/section metadata retained |

Comparison strategies from the prior RAG project (fixed_size, semantic,
sentence_window, hierarchical, contextual_retrieval, propositional) are
internal to a chunking benchmark and are not exposed in the UI or the API.

## Uploaded documents

Uploaded files are chunked with the generic chunker and keep whatever location
metadata the extractor produced (`page` for PDFs, `section` for HTML/DOCX
headings, row keys for CSV/JSON). Rates are never injected. `strategy` is
`recursive` on these chunks and `dataset_version` reflects the snapshot they
were appended to.

## What exists today

Implemented: the chunk text builders for nodes, national notes, NOM requirements
and GIR/complementary rules, and the recursive upload chunker
(`build_upload_chunks`, strategy `recursive`, `UPLOAD_MAX_TOKENS` 400 tokens)
with uploaded metadata `filename`, `chunk_index`, `chunk_count`,
`source_sha256`, `source_title`. Contract tests assert every metadata key on
every kind.

The named helper `chunk_text` from the original design lives in the service as
the per-kind builders; the node helper is `chunk_node_text`.
