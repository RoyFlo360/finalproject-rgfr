# Project Instructions

## Precedence
1. Plan: `plan.md` is the approved source of truth for scope and architecture.
   Changes to scope or architecture require updating `plan.md` first.
2. Rules: `rules/*.md` are prescriptive ("what a change must do").
3. Docs: `docs/*.md` are descriptive ("what the system is").
4. Code and tests are ground truth for current behaviour; a conflict is a defect
   in the lower document and is fixed in the same change.

## Working agreement
- The project starts as a plan. Do not write application code until the plan is
  approved.
- Source material is read-only: `../master_ai_engineering_lidr` and
  `../arancel-mx` are reference repositories. Never edit them from this project.
- Reuse arancel-mx parsers/normalisers by copying or importing, never by forking
  the upstream contract silently. Record every deviation in `docs/migration.md`.
- No LLM output may be presented as a legal determination. Every answer carries
  citations, a confidence signal and an abstention path.
- Do not invent dataset facts; read them from the DuckDB snapshot and record the
  dataset version used.

## Verification
- Evidence, not assertions: every milestone closes with a command that ran and
  its output.
- Hermetic tests by default; live Postgres/pgvector tests opt-in by marker.
