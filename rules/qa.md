# QA rules

What "done" means and what evidence a change must carry. Prescriptive. See
`rules/testing.md` for technique, `rules/documentation.md` for the duty to
update.

## 1. Definition of done

A change is done only when all of these hold:

1. The spec exists and was accepted before the code; its Verification section
   holds the commands and their output; its status is `Implemented` only when
   that evidence exists.
2. Code is in the owning module, through public ports/schemas, with no
   backwards import and no import-time I/O.
3. Tests exist in the required categories for the change (unit, integration,
   contract, security, maintainability, BDD as applicable); the default suite
   is green and did not shrink.
4. `uv run ruff check --no-cache .` is clean.
5. Docs and rules invalidated by the change are updated in the same change
   (see `rules/documentation.md` §3 and `rules/closeout.md`).
6. The docs link test passes: `tests/test_docs_links.py` (and its
   `PLANNED_PATHS` allow-list is pruned of every file the change created).
7. New or changed settings are in `Settings`, `.env.example`, `README.md` and
   `docs/operations.md`; new dependencies are in `docs/technologies.md`.
8. No real provider call, real key or network access happened in the default
   suite.
9. Container files changed → `docker compose config --quiet` passes and
   `tests/test_docker_setup.py` is green.
10. Migrations changed → upgrade and downgrade pass on a temporary SQLite
    database (`@postgres` where the DDL is Postgres-only).

A partial item is reported as not done, with the missing command or file
named.

## 2. Evidence commands

Run from the repository root (PowerShell or bash):

```bash
uv run ruff check --no-cache .
uv run pytest -q
uv run pytest -q -m smoke
uv run pytest -q tests/test_docs_links.py
docker compose config --quiet        # only when container files changed
```

- Paste the exact command and its output summary (passed/failed counts) in the
  spec's Verification section and in the change report.
- A test that did not run is not evidence. A skipped opt-in test is recorded
  as skipped, with the missing prerequisite named.
- `uv run ruff check --fix` is not a substitute for the gate; the check must
  pass afterwards.

## 3. Markers

The marker set registered in `pyproject.toml`:

| Marker | Meaning | Prerequisite (skipped without it) |
| --- | --- | --- |
| `smoke` | fast hermetic subset run on every CI trigger | none |
| `postgres` | needs a real Postgres + pgvector database | `TEST_DATABASE_URL` |
| `real_data` | reads the arancel-mx snapshot on disk | the snapshot under `SNAPSHOT_PATH` or the default path |
| `live_llm` | calls a real provider | `RAG_LIVE_LLM=1` and a provider key |
| `ui` | drives the JS UI with Playwright against a running server | `PLAYWRIGHT_UI=1` and a running server |
| `performance` | bounded performance tests (deterministic fakes; scheduled job) | none (runs in the default suite; the `quality.yml` job selects `-m performance`) |

- The default suite is hermetic: no marker prerequisite means the test must
  pass with no network, no database and fake keys.
- Never let a mutated default reach a real model: an autouse fixture stubs the
  provider factories; `LLM_FAKE=true` selects the fake LLM.
- Opt-in markers are skipped automatically by the fixture in
  `tests/conftest.py` when the prerequisite is absent; a test must not read
  the prerequisite itself.

## 4. Baseline count

- The baseline hermetic suite count after spec 027 is **871 tests**
  (`uv run pytest -q` → 871 passed, 9 skipped on 2027-01-01). The 9 skipped are
  opt-in only: 5 `@postgres` in `tests/integration/test_migrations_0002.py`,
  2 `@postgres` in `tests/integration/test_postgres_store.py`,
  1 `@postgres`/`@real_data` in `tests/evals/test_golden_thresholds.py`, 2 `@ui`.
- Current evidence commands at that baseline:
  - `uv run ruff check --no-cache .` → All checks passed!
  - `uv run pytest -q` → 871 passed, 9 skipped.
  - `TEST_DATABASE_URL=postgresql+psycopg://postgres@127.0.0.1:55432/customs_test uv run pytest -q -m postgres` → 6 passed.
  - `uv run pytest -q -m smoke` → 8 passed.
  - `uv run pytest -q tests/test_docs_links.py` → 33 passed.
  - `uv run python scripts/check_contract.py` → OK: all 12 UI-consumed routes are declared in the OpenAPI schema.
- Post-ingestion end-to-end check without chat-LLM calls:
  `uv run python scripts/e2e_no_llm.py` → 22 checks passed, 0 failed
  (`FakeLLMClient` for chat, real OpenAI embeddings for query vectors, real
  Postgres corpus). Run it after a snapshot ingestion.
- Record the current count in the change report. A suite that shrinks without
  an explanation is a regression; never delete or weaken a test to pass.
  Update the baseline in this rule in the change that intentionally moves it.
- M2+ workers: the suite grows with each subsystem; the final count is
  reported per change, not retrofitted here.

## 5. Category expectations per change

| Change touches | Required tests |
| --- | --- |
| pure logic (schemas, validators, chunking, cleaning, RRF, confidence, scope gate) | unit tests, including boundary values and one test per decision-table row |
| a route or status/error shape | happy path, schema validation, every error branch, unknown field, correlation ids, OpenAPI presence |
| a stage or the pipeline | unit per stage, integration on in-memory store + fake embedder (swap, unchanged, failure, append) |
| a chunk contract field | contract test asserting every metadata key on every kind |
| retrieval or fusion | unit RRF math, integration with fakes, `postgres` test when SQL changes |
| guardrails, scope gate, injection | security tests, zero-call assertions for off-topic refusals |
| an import boundary | maintainability test asserting the allowed public modules |
| a user-visible behaviour | a Gherkin feature (`tests/bdd/features/` or `tests/ui/features/`) tagged `@smoke` where it is on the critical path |
| metrics/evals thresholds | golden-set shape test; threshold test behind `real_data` + `postgres` |

TDD: write the failing test first; the red state is observed, not assumed.

## 6. CI job order

`lint` (ruff) gates everything; then `image` (Docker push, immutable `sha-<commit>`
tag) and `regression` (hermetic `pytest -q`, no LLM) run in parallel; then
`smoke` (mocked-LLM smoke subset, docs links, route contract) and `ui-smoke`
(headless Chromium `@ui` against a static server) run in parallel; then
`image-verified` promotes the pushed image to `:verified` (and `:latest` on
`main`) only when `image`, `regression`, `smoke` and `ui-smoke` all succeeded.
`tests/test_ci_workflow.py` pins the graph; see `docs/operations.md` (CI job graph).
Heavy or paid jobs (mutation, performance, live LLM, evals) are scheduled or
manually dispatched, never on every push. Real keys are never in the repo or
CI logs; only dummy syntactically valid keys for hermetic config tests.

## 7. Mutation

- Scope: confidence rubric, RRF fusion, rerank wrapper, cleaning routing,
  guardrail decisions, scope gate, agent loop stop conditions and tool
  allow-list (spec 023), chunker selection, abstention.
- Run `mutmut` in a Linux container (it does not run natively on Windows).
- Report the mapped mutation score and the unmapped count separately; triage
  every survivor; never lower a threshold to hide a survivor.

## 8. Reporting

End every change report with:

- the list of files written (exact repo-relative paths);
- `git status --short`;
- the evidence commands and their exact output summary;
- any skipped opt-in tests and why;
- the current suite count against the baseline;
- any deviation from a spec or rule, named explicitly.

## 9. What fails QA immediately

- A passing claim with no command output.
- A doc that describes unbuilt behaviour as implemented.
- A new backticked or linked path to a file that does not exist (or the
  `PLANNED_PATHS` allow-list left stale after a file landed).
- A test weakened, skipped without a marker prerequisite, or deleted to pass.
- A real key, real network call or real model in the default suite.
- A secret, stack trace or query text in a response or log.
