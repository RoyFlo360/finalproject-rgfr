# Documentation

`docs/` describes what the system **is** — **PACA — Product Analysis &
Classification Agent** (package `customs_rag`). Prescriptive rules live in
[`rules/`](../rules/README.md); the approved plan is [`plan.md`](../plan.md);
decision specs are in [`specs/`](../specs/README.md).

A document is marked **implemented** when it describes code that exists, and
**PLANNED — not yet implemented** when it describes a subsystem whose spec is
accepted but whose code has not landed. Current state: milestones M1–M11 are
implemented (specs 001–025, including the PACA product name, agent trace log
files, prompt-injection refusal, Logfire export, Redis response cache, reranker
default-on, review feedback exporter, scheduled quality workflows, usage
ledger/metrics and the optional bounded classification agent with read-only
tools); the corpus is ingested into Postgres, the API routers, JS UI and
evals exist. `docker compose up` was
verified on 2026-12-25 (four healthy services, migrations applied, auto-ingest
30,235 chunks, `/v1/snapshot` 200).

## Reading order

1. [`architecture.md`](architecture.md) — modules, one-way dependencies, ports
   and adapters, composition root, request path, container view, CORS,
   correlation ids. **Implemented**.
2. [`data-model.md`](data-model.md) — Postgres/pgvector schema, chunk metadata
   contract, provenance. **Implemented** (migrations `0002_corpus`,
   `0003_conversations`, `0004_request_log_context`).
3. [`pipeline.md`](pipeline.md) — the eight-stage ingestion pipeline, cleaning
   routes, replace/append, GIR extraction. **Implemented**.
4. [`chunking.md`](chunking.md) — `hierarchical_structural` strategy, all
   levels, text format, metadata, chunk ids. **Implemented**.
5. [`retrieval.md`](retrieval.md) — hybrid search, RRF, optional rerank, rate
   filter path, degradation. **Implemented** (reranker enabled by default, spec 019).
6. [`classification.md`](classification.md) — scope gate, query processing,
   confidence rubric, abstention, citations, guardrails, answer statuses.
   **Implemented**.
7. [`data-flows.md`](data-flows.md) — ingestion, classify, chat and
   degradation flows. **Implemented**.
8. [`observability.md`](observability.md) — structlog, trace events, Logfire
   redaction, metrics. Logging, correlation, events, the Postgres trace sink,
   agent trace log files, Logfire export, the usage ledger and the metrics
   are **implemented**.
9. [`operations.md`](operations.md) — local run, Postgres, compose, migrations,
   ingestion, settings. **Implemented**.
10. [`technologies.md`](technologies.md) — dependencies, models, prices, caps.
    **Implemented** (current `pyproject.toml`).
11. [`migration.md`](migration.md) — what is taken from `arancel-mx` and
    `master_ai_engineering_lidr`, deviations, attribution. **Implemented**
    (record); code copies are **implemented** (see deviations).
12. [`glossary.md`](glossary.md) — terms and concepts. **Implemented**.

## Index

| Document | What it covers | State |
| --- | --- | --- |
| [`architecture.md`](architecture.md) | modules, dependencies, ports, request path, containers, CORS, correlation | implemented |
| [`data-model.md`](data-model.md) | Postgres schema, vector/FTS indexes, chunk metadata contract, provenance | implemented |
| [`data-flows.md`](data-flows.md) | ingestion, classify, chat, review/trace flows and the degradation matrix | implemented |
| [`pipeline.md`](pipeline.md) | extract → clean → normalize → validate → reconcile → chunk → embed → index | implemented |
| [`chunking.md`](chunking.md) | strategy, text format, metadata keys, chunk ids, uploads | implemented |
| [`retrieval.md`](retrieval.md) | vector + lexical SQL, RRF, rerank, rate filter, degradation | implemented |
| [`classification.md`](classification.md) | scope gate, query processing, confidence, abstention, citations, guardrails | implemented |
| [`observability.md`](observability.md) | structlog, trace events, agent trace log files, never-logged, Logfire, metrics | logging, events, trace sink, agent trace logs, Logfire export, usage ledger and metrics implemented |
| [`operations.md`](operations.md) | local run, Postgres, compose, migrations, ingestion, settings | implemented |
| [`technologies.md`](technologies.md) | dependencies, models, prices, limits | implemented |
| [`migration.md`](migration.md) | reference projects, DuckDB contract, GIR pages, deviations, NOTICE | implemented (record) |
| [`glossary.md`](glossary.md) | terms and concepts | implemented |
| [`decisions.md`](decisions.md) | spec index and the decision log | implemented |
| [ui-consumed-routes.json](contract/ui-consumed-routes.json) | UI-consumed `{method, path}` list, checked by `scripts/check_contract.py` | implemented |
| [0000-template.md](decisions/0000-template.md) | decision record template | template |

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
