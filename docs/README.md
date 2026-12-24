# Documentation

`docs/` describes what the system **is**. Prescriptive rules live in
[`rules/`](../rules/README.md); the approved plan is [`plan.md`](../plan.md);
decision specs are in [`specs/`](../specs/README.md).

This index grows as the plan is reviewed. Implemented documents:

- [`architecture.md`](architecture.md) — services, boundaries, container view, data flow (M1).
- [`operations.md`](operations.md) — local dev, docker compose, migrations.
- [`decisions.md`](decisions.md) — spec index and the decision log.

Planned documents:

- `data-model.md` — Postgres/pgvector schema, chunk contract, record provenance.
- `pipeline.md` — extract → clean → normalize → validate → reconcile → chunk → embed → index.
- `chunking.md` — the strategy catalogue, the hierarchical-structural principal strategy, metadata contract.
- `retrieval.md` — hybrid retrieval, fusion, reranking, confidence and abstention.
- `observability.md` — structured logs, agent trace events, error tracking, dashboards.
- `migration.md` — what is taken from `arancel-mx` and from `master_ai_engineering_lidr`, and why.
- `technologies.md` — dependencies, models, prices, caps.
- `glossary.md` — terms and concepts.
- [`decisions/`](decisions/) — numbered decision records ([`0000-template.md`](decisions/0000-template.md)), for choices that
  are not yet a spec.

## Status

`architecture.md`, `operations.md` and `decisions.md` exist (M1). The planned
list is not yet implemented; a document is added when the subsystem it describes
is specified and built.

## Sourcing note

Two reference repos inform this project and are not part of it:
`../master_ai_engineering_lidr` (RAG patterns) and `../arancel-mx` (customs data
pipeline and DuckDB contract). Cite the path and symbol when a doc depends on
them.
