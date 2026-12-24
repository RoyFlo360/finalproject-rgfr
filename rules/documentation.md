# Documentation rules

Documentation is part of the change, not a follow-up. A change is finished only
when every artifact it invalidated is updated in the same change.

## 1. Specs are mandatory

Every feature, subsystem, endpoint, schema, pipeline stage, guardrail, CI job or
evaluation work item is **spec-first**: a numbered spec in `specs/` exists and
is accepted before code is written. No spec, no implementation.

A spec is required for:

- a new endpoint, response shape or error contract;
- a new pipeline stage, chunker strategy, extractor, embedder adapter or store
  table;
- a change to a public payload, default, threshold or status code;
- a new dependency or external service;
- any behaviour a test or Gherkin feature asserts.

A typo, a test-only correction and a docs-only clarification do not need a spec;
when in doubt write one â€” drafts are cheap.

### Spec lifecycle

| Status | Means |
| --- | --- |
| Draft | Being argued. No code depends on it. |
| Accepted | Approach settled; code may be written against it. |
| Implemented | Code exists, Verification holds real evidence, suite is green. |
| Superseded by NNN | Replaced; kept for the record. |

- Copy `specs/TEMPLATE.md` to the next free number: `specs/NNN-<slug>.md`.
- Never reuse or delete a superseded number.
- Do not mark `Implemented` because code compiles. Verification names the tests
  and pastes the command output.
- If part of a spec is unverified, say so on its own line.

## 2. Where content lives

| Content | Location |
| --- | --- |
| Quickstart, how to run | `README.md` |
| Approved scope and architecture | `plan.md` |
| Why a decision was made, with verification | `specs/NNN-*.md` |
| What the system **is** | `docs/` |
| What a change **must** do | `rules/` |
| Agent/operator orientation | `AGENTS.md` |

Plans and reports live at the repository root and are never linked from `docs/`.

### Prompts

- All prompt text lives in top-level `prompts/<use_case>/<version>/<role>.j2`
  (Jinja2), one file per role (`system.j2`, `user.j2`, `examples.j2`, â€¦).
- A prompt is **never** built with f-strings, `+`, `%` or `.format()` in Python;
  code only calls `src/customs_rag/shared/prompt_loader.py`.
- A behavioural prompt change is a **new version directory** (`v2/`), not an edit
  to a shipped version. The call site passes `version=`, and the response echoes
  `prompt_version`.
- `StrictUndefined` is on: a typo in a template variable fails at render time.
- Editing a prompt is a single `.j2` file change; if it changes the contract or
  semantics, update the owning spec and bump the version.

## 3. The duty to update

In the same change as the code:

| If you changed | Update |
| --- | --- |
| An endpoint, status code or error body | `docs/architecture.md`, `docs/data-flows.md`, `rules/api.md` |
| A request/response schema or field bound | `docs/data-model.md`, `rules/api.md` |
| A pipeline stage or its order | `docs/pipeline.md`, `rules/pipeline.md` |
| A chunk contract field or strategy | `docs/chunking.md`, `rules/chunking.md` |
| Retrieval, fusion, rerank, confidence, abstention | `docs/retrieval.md`, `rules/retrieval.md` |
| A log event, trace field or error-tracking behaviour | `docs/observability.md` |
| A default, port, env var or migration | `docs/operations.md`, `.env.example` |
| A dependency, model, price or cap | `docs/technologies.md` |
| A term or concept | `docs/glossary.md` |
| A spec written/implemented/superseded | `docs/decisions.md` |
| A convention, layout or test rule | `rules/` |
| A security-relevant behaviour | `rules/security.md` |
| A prompt template, prompt version or prompt variable | `prompts/<use_case>/<version>/`, the owning spec, `docs/retrieval.md`; prompt text never lives in Python |
| A file added to `docs/` or `rules/` | that folder's `README.md` index |
| A setting added or renamed | `.env.example` and `README.md` |
| Anything a user sees or types | `README.md` quickstart row |

## 4. README and project documentation

- `README.md` is the quickstart: what the project is, how to run it, the
  commands, the endpoints, the settings that matter. One line or one row per
  change, not a manual.
- `docs/README.md` is the index and reading order; every file in `docs/` is
  linked from it.
- `rules/README.md` indexes every rule file.
- `specs/README.md` indexes every spec with its status.
- When a runnable command, env var, port, model name, threshold or default
  changes, the README and `docs/operations.md` change with it.

## 5. Drift is a defect

- Code and docs disagreeing is a defect in one of them; decide which and fix it
  in the same change.
- Precedence: code and tests â†’ implemented spec â†’ `plan.md` â†’ `AGENTS.md` â†’
  `rules/` â†’ `docs/`.
- Stale numbers count as drift: test counts, model names, versions, ports,
  defaults, thresholds.
- A renamed or deleted file must disappear from every document in the same
  change.

## 6. Structural enforcement

- `tests/test_docs_links.py` checks that Markdown links and inline path tokens
  under `docs/` and `rules/` resolve, that folder indexes link every file, and
  that every spec appears in `docs/decisions.md`.
- It proves structure, not truth; prose accuracy remains the author's job.
- Gherkin `.feature` files are the behavioural documentation of the system and
  must stay in sync with the implemented behaviour.

## 7. Style

- English, concise, factual. No marketing prose, no emoji.
- Name the file, endpoint, constant or command; avoid vague claims.
- State limits and known defects plainly.
- Mark anything not yet built as `PLANNED â€” not yet implemented`; do not
  describe it as existing.
- Past and future belong in specs and plans, not in `docs/`, which describes
  what exists now.
