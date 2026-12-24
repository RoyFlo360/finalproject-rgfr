# Chunking rules

What a chunk **must** look like and how text is split. Descriptive reference:
`docs/chunking.md`, `docs/data-model.md`.

## 1. All levels, one chunk per node

- Tariff nodes are chunked at **every** level: `hs2`, `hs4`, `hs6`,
  `fraccion8`, `nico10`. Leaf-only chunking is forbidden: most leaf
  descriptions are short ("Las demás.") and the discriminative text lives on
  coarse levels.
- One chunk per hierarchy node, with its ancestor path in the text.
- Ancestor path lines use the labels `Capítulo` (hs2), `Partida` (hs4),
  `Subpartida` (hs6), `Fracción` (fraccion8), `NICO` (nico10). Only levels in
  the node's ancestor chain are emitted. A `nico10` chunk is preceded by its
  `fracción` line.
- Description text is the snapshot description verbatim (trimmed); the unit
  line is `Unidad: <unit_name>`.

## 2. Rates are never in the text

- IGI and IGE values, kinds and texts live in chunk metadata only:
  `igi_text`, `igi_kind`, `igi_value`, `ige_text`, `ige_kind`, `ige_value`.
- A chunk's embedded text must not contain a rate value or the words for it.
- A unit line is allowed in the text; a rate line is not.
- A rate change must never require re-embedding: changing a rate edits
  metadata only (resolved at answer time from `rate_effective_from/to`).
- Rate questions are answered by the structured filter path
  (`rules/retrieval.md`), not by semantic similarity.

## 3. Metadata contract is mandatory

Every chunk's `metadata` JSONB must contain **every** key of
`REQUIRED_CHUNK_METADATA_KEYS` in `src/customs_rag/corpus/schemas.py`:

`chunk_id`, `document_id`, `kind`, `strategy`, `level`, `code`,
`formatted_code`, `description`, `parent_path`, `igi_text`, `igi_kind`,
`igi_value`, `ige_text`, `ige_kind`, `ige_value`, `unit_code`, `unit_name`,
`ligie_version`, `dataset_version`, `record_id`, `record_hash`,
`source_document_id`, `source_authority`, `source_url`, `source_sha256`,
`source_title`, `page`, `section`, `effective_from`, `effective_to`,
`rate_effective_from`, `rate_effective_to`, `validity_basis`, `chunk_hash`,
`snapshot_id`.

- A chunk missing any key is a defect; the contract test asserts the full set
  on every chunk kind.
- Key names are exact; JSONB filters and citations read them by name.
- `kind` is one of `tariff_node`, `national_note`, `nom_requirement`,
  `gir_rule`, `uploaded_doc`.
- `parent_path` is a list of `{level, code, description}` from the root to the
  parent of the node.
- `chunk_hash` is the SHA-256 hex digest of the normalized chunk text;
  `token_count` is the `tiktoken` `cl100k_base` count.
- Adding or renaming a key is a spec change; it updates the tuple,
  `docs/data-model.md`, `docs/chunking.md` and the contract test together.

## 4. Chunk ids are deterministic

| Kind | Chunk id | Document id |
| --- | --- | --- |
| tariff node | `chunk_node_<code>` | `doc_node_<code>` |
| national note | `chunk_note_<chapter>_<note_number>` | `doc_note_<chapter>_<note_number>` |
| NOM requirement | `chunk_nom_<first 12 of nom_requirement_id>` | `doc_nom_<first 12>` |
| GIR | `chunk_gir_<n>` | `doc_gir` |
| Complementary rule | `chunk_rc_<n>` | `doc_gir` |
| uploaded doc | `chunk_doc_<first 12 of sha256>_<n>` | `doc_upload_<first 12 of sha256>` |

- Re-running a snapshot produces the same ids: replace swaps rows rather than
  duplicating them.
- No random or timestamp-based id components.

## 5. Strategy per source

- Principal strategy `hierarchical_structural` for tariff nodes, national
  notes, NOM requirements and GIR rules; `strategy` metadata equals that
  string.
- Uploaded documents use the generic `recursive` chunker with page/section
  metadata; `strategy` metadata is `recursive`.
- Comparison strategies (fixed_size, semantic, sentence_window, hierarchical,
  contextual_retrieval, propositional) stay internal to a benchmark and are
  never selectable from the API or the UI.

## 6. Non-node text templates

| Kind | Text |
| --- | --- |
| `national_note` | `Nota nacional del Capítulo 04, nota 1: <text>` |
| `nom_requirement` | `Requisito NOM para la fracción 0402.10.01 — NOM-222-SCFI/SAGARPA-2018 (numeral 1, import_noms), alcance: <scope>, Anexo 2.4.1 p. 481` |
| `gir_rule` | `Regla General Interpretativa 6 — <text>` or `Regla Complementaria 10ª — <text>` |

## 7. Cleaning before chunking

- Control characters and extra whitespace are cleaned in the clean stage, not
  in the chunker.
- Duplicate chunk texts by `chunk_hash` are dropped before embedding.
- Cleaning never invents a description or a rate; an empty description falls
  back to a text that keeps the code.

## 8. Tests required

- Unit: chunk text for each level; a `nico10` chunk includes the fracción
  line; every metadata key present on every kind; deterministic ids; no rate
  value in any chunk text; hash and token count deterministic.
- Contract: metadata key set on real chunks; chunk count equality on the real
  snapshot (`@real_data`): 26,648 node chunks + 266 notes + 3,305 NOM + 16 GIR
  chunks.
- Uploaded-doc chunks carry `page`/`section` metadata where the extractor
  produced it.

See `rules/testing.md` and `rules/qa.md`.
