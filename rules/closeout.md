# Closeout rules

Finishing a change: which files must be updated before it is closed. This is
the checklist form of `rules/documentation.md` §3; when the two differ,
`rules/documentation.md` wins.

## 1. Before you stop

1. Run the evidence commands (`rules/qa.md` §2): `uv run ruff check --no-cache .`,
   `uv run pytest -q`, `uv run pytest -q -m smoke`, and
   `docker compose config --quiet` when container files changed.
2. Update the owning spec's **Verification** section with the commands and
   their output; set the spec to `Implemented` only when the evidence exists.
3. Update the documents and rules the change invalidated (table below), in the
   same change.
4. Run `uv run pytest -q tests/test_docs_links.py` and fix every broken link
   or path token. If the change created a file listed in the test's
   `PLANNED_PATHS` allow-list, that entry is removed in the same change.
5. Add or update the folder index: every new file under `docs/` or `rules/`
   is linked from that folder's `README.md`.
6. Record the new setting in `Settings`, `.env.example`, `README.md` and
   `docs/operations.md`; a new dependency in `docs/technologies.md`.
7. Append a gotcha entry only when a trap has cost real time twice, and never
   renumber or delete an existing entry.
8. Report the files written, `git status --short`, the commands and their
   output summary, the suite count, and any deviation named explicitly.

## 2. The update table

| If you changed | Update |
| --- | --- |
| An endpoint, status code or error body | `docs/architecture.md`, `docs/data-flows.md`, `rules/api.md` |
| A request/response schema or field bound | `docs/data-model.md`, `rules/api.md`, `rules/security.md` (caps) |
| A pipeline stage or its order | `docs/pipeline.md`, `rules/pipeline.md`, `docs/data-flows.md` |
| A chunk contract field or strategy | `docs/chunking.md`, `rules/chunking.md`, `docs/data-model.md` |
| Retrieval, fusion, rerank, confidence, abstention | `docs/retrieval.md`, `rules/retrieval.md`, `docs/classification.md` |
| A log event, trace field or error-tracking behaviour | `docs/observability.md` |
| A default, port, env var or migration | `docs/operations.md`, `docs/technologies.md` (limits), `.env.example`, `README.md` |
| A dependency, model, price or cap | `docs/technologies.md` |
| A term or concept | `docs/glossary.md` |
| A spec written/implemented/superseded | `docs/decisions.md` |
| A convention, layout or test rule | `rules/` |
| A security-relevant behaviour | `rules/security.md` |
| A prompt template, prompt version or prompt variable | `prompts/<use_case>/<version>/`, the owning spec, `docs/retrieval.md` (or `docs/classification.md`); prompt text never lives in Python |
| A file added to `docs/` or `rules/` | that folder's `README.md` index |
| A setting added or renamed | `.env.example` and `README.md` |
| Anything a user sees or types | `README.md` quickstart row |
| A schema table, index or vector/FTS detail | `docs/data-model.md`, `rules/data.md` |
| The scope gate, guardrails or the never-logged list | `docs/classification.md`, `docs/observability.md`, `rules/security.md` |
| A read contract or provenance field | `docs/migration.md`, `rules/data.md` |

## 3. Status markers

- Mark anything not yet built as `PLANNED — not yet implemented`; never
  describe it as existing.
- Move a row from PLANNED to implemented in the change that lands the code,
  including the folder README index rows and the `docs/README.md` state table.
- `rules/README.md` and `docs/README.md` index every file in their folder; the
  docs link test enforces both.

## 4. Precedence when sources disagree

Code and tests → implemented spec → `plan.md` → `AGENTS.md` → `rules/` →
`docs/`. A disagreement is a defect in the lower source; fix it in the same
change and say which source was wrong.

## 5. Files never edited by a feature change

- `docs/decisions.md` is edited only to record a spec/decision change (a new
  link or a status), not to describe a subsystem.
- `mockups/` is frozen history and is not modified; the final mockup is
  `mockups/05-estacion-v2.html`.
- `NOTICE` and `LICENSE` change only when attribution changes (new copied
  code, new dependency licence).
- The reference projects `../arancel-mx` and `../master_ai_engineering_lidr`
  are read-only.

## 6. Closeout report template

```text
Files written: <repo-relative paths>
git status --short: <output>
Commands: <each command and its output summary>
Suite: <N> passed (<baseline> baseline)
Skipped: <marker tests skipped and why>
Deviations: <spec/rule deviations, or None>
```
