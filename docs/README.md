# Documentation

`docs/` describes what the system **is**. Prescriptive rules live in
[`rules/`](../rules/README.md); the approved plan is [`plan.md`](../plan.md);
decision specs are in [`specs/`](../specs/README.md).

This index grows as the plan is reviewed. Planned documents:

- `architecture.md` — services, boundaries, container view, data flow.
- `data-model.md` — Postgres/pgvector schema, chunk contract, record provenance.
- `pipeline.md` — extract → clean → normalize → validate → reconcile → chunk → embed → index.
- `chunking.md` — the strategy catalogue, the hierarchical-structural principal strategy, metadata contract.
- `retrieval.md` — hybrid retrieval, fusion, reranking, confidence and abstention.
- `observability.md` — structured logs, agent trace events, error tracking, dashboards.
- `migration.md` — what is taken from `arancel-mx` and from `master_ai_engineering_lidr`, and why.
- `operations.md` — local dev, docker compose, migrations, runbooks.
- `technologies.md` — dependencies, models, prices, caps.
- `glossary.md` — terms and concepts.
- [`decisions.md`](decisions.md) — spec index and the decision log.
- `decisions/` — numbered decision records (`0000-template.md`), for choices that
  are not yet a spec.

## Status

No document other than `decisions.md` exists yet; the list above is planned,
not implemented. A document is added when the subsystem it describes is
specified and built.

## Sourcing note

Two reference repos inform this project and are not part of it:
`../master_ai_engineering_lidr` (RAG patterns) and `../arancel-mx` (customs data
pipeline and DuckDB contract). Cite the path and symbol when a doc depends on
them.
