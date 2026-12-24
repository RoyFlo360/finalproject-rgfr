# Documentation

`docs/` describes what the system **is**. Prescriptive rules live in
[`rules/`](../rules/README.md); the approved plan is [`plan.md`](../plan.md);
decision specs are in [`specs/`](../specs/README.md).

A document is marked **implemented** when it describes code that exists, and
**PLANNED — not yet implemented** when it describes a subsystem whose spec is
accepted but whose code has not landed. Current milestone: M1 (skeleton,
config, health, migrations baseline, CI); specs 002–006 are accepted and their
subsystems are PLANNED.

## Reading order

1. [`architecture.md`](architecture.md) — modules, one-way dependencies, ports
   and adapters, composition root, request path, container view, CORS,
   correlation ids. **Implemented (M1)** with PLANNED sections marked.
2. [`data-model.md`](data-model.md) — Postgres/pgvector schema, chunk metadata
   contract, provenance. **PLANNED** (contracts pinned).
3. [`pipeline.md`](pipeline.md) — the eight-stage ingestion pipeline, cleaning
   routes, replace/append, GIR extraction. **PLANNED**.
4. [`chunking.md`](chunking.md) — `hierarchical_structural` strategy, all
   levels, text format, metadata, chunk ids. **PLANNED**.
5. [`retrieval.md`](retrieval.md) — hybrid search, RRF, optional rerank, rate
   filter path, degradation. **PLANNED** (port contract implemented).
6. [`classification.md`](classification.md) — scope gate, query processing,
   confidence rubric, abstention, citations, guardrails, answer statuses.
   **PLANNED** (schemas and ports implemented).
7. [`data-flows.md`](data-flows.md) — ingestion, classify, chat and
   degradation flows. **PLANNED**.
8. [`observability.md`](observability.md) — structlog, trace events, Logfire
   redaction, metrics. Logging and correlation **implemented**; the rest
   **PLANNED**.
9. [`operations.md`](operations.md) — local run, Postgres, compose, migrations,
   ingestion, settings. **Implemented (M1)** with PLANNED sections marked.
10. [`technologies.md`](technologies.md) — dependencies, models, prices, caps.
    **Implemented** (current `pyproject.toml`).
11. [`migration.md`](migration.md) — what is taken from `arancel-mx` and
    `master_ai_engineering_lidr`, deviations, attribution. **Implemented**
    (record); code copies are **PLANNED**.
12. [`glossary.md`](glossary.md) — terms and concepts. **Implemented**.

## Index

| Document | What it covers | State |
| --- | --- | --- |
| [`architecture.md`](architecture.md) | modules, dependencies, ports, request path, containers, CORS, correlation | implemented (M1) + planned sections |
| [`data-model.md`](data-model.md) | Postgres schema, vector/FTS indexes, chunk metadata contract, provenance | PLANNED |
| [`data-flows.md`](data-flows.md) | ingestion, classify, chat, review/trace flows and the degradation matrix | PLANNED |
| [`pipeline.md`](pipeline.md) | extract → clean → normalize → validate → reconcile → chunk → embed → index | PLANNED |
| [`chunking.md`](chunking.md) | strategy, text format, metadata keys, chunk ids, uploads | PLANNED |
| [`retrieval.md`](retrieval.md) | vector + lexical SQL, RRF, rerank, rate filter, degradation | PLANNED |
| [`classification.md`](classification.md) | scope gate, query processing, confidence, abstention, citations, guardrails | PLANNED |
| [`observability.md`](observability.md) | structlog, trace events, never-logged, Logfire, metrics | logging implemented; rest PLANNED |
| [`operations.md`](operations.md) | local run, Postgres, compose, migrations, ingestion, settings | implemented (M1) + planned sections |
| [`technologies.md`](technologies.md) | dependencies, models, prices, limits | implemented |
| [`migration.md`](migration.md) | reference projects, DuckDB contract, GIR pages, deviations, NOTICE | implemented (record) |
| [`glossary.md`](glossary.md) | terms and concepts | implemented |
| [`decisions.md`](decisions.md) | spec index and the decision log | implemented |
| [`0000-template.md`](decisions/0000-template.md) | decision record template | template |

## Sourcing note

Two reference repos inform this project and are not part of it:
`../master_ai_engineering_lidr` (RAG patterns) and `../arancel-mx` (customs
data pipeline and DuckDB contract). Cite the path and symbol when a doc depends
on them; the migration record is [`migration.md`](migration.md).

## Maintaining this index

Every Markdown file under `docs/` must be linked from this page;
`tests/test_docs_links.py` enforces it. When a document describes a subsystem
that is still PLANNED, keep the marker accurate: move a row from PLANNED to
implemented in the change that lands the code, not before.
