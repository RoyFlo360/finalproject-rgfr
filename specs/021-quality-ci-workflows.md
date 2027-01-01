# 021 — Scheduled quality workflows: performance and mutation jobs

- **Status:** Implemented
- **Date:** 2026-12-29
- **Scope:** `.github/workflows/quality.yml` (new), `pyproject.toml` (marker + `[tool.mutmut]`), `tests/performance/test_call_counts.py`, `tests/test_quality_workflow.py` (new), `tests/evals/test_golden_thresholds.py` (new), `docs/operations.md`, `docs/decisions.md`, `rules/testing.md`, `rules/qa.md`, `rules/README.md`, `README.md`, `AGENTS.md`, `specs/README.md`
- **Supersedes / Superseded by:** extends the CI job graph of spec 011 (the main `ci.yml` graph is unchanged; heavy jobs are separate, scheduled/manual only)

## Problem

`rules/testing.md` §12 and `rules/qa.md` §6 require heavy or paid jobs —
mutation, performance, live LLM, evals — to be scheduled or manually dispatched,
never on every push. Today only the main `ci.yml` exists; there is no scheduled
or manual workflow, `tests/performance/test_call_counts.py` has no
`performance` marker, and the golden threshold gate test named in spec 006
(`tests/evals/test_golden_thresholds.py`) is missing.

## Goals

- `.github/workflows/quality.yml` on `workflow_dispatch` + weekly `schedule`
  (`cron`), top-level `permissions: contents: read`, concurrency group
  `quality-${{ github.ref }}` (`cancel-in-progress: true`), actions pinned to
  the node24 majors already used by `ci.yml` (`actions/checkout@v7`,
  `astral-sh/setup-uv@v10.4.2`).
- Job `performance`: `uv sync --frozen --all-groups`, `uv run pytest -q -m
  performance`.
- Job `mutation`: `uv sync --frozen --all-groups`, `uv run mutmut run` over the
  configured decision-logic paths (confidence rubric, RRF, rerank wrapper,
  cleaning routing, guardrails, scope gate, chunker selection, abstention),
  then `uv run mutmut results --all true` (or the mutmut 3.8.1 equivalent).
- `performance` pytest marker registered in `pyproject.toml`.
- `[tool.mutmut]` configuration accepted by installed mutmut 3.8.1 (verify with
  the package's config reader; if mutmut reads `setup.cfg` instead, use that
  file and document it).
- `tests/evals/test_golden_thresholds.py`: marked `@real_data` + `@postgres`,
  runs `evals/run.py` against the real store with `FakeLLM` and asserts the
  `gate` result against `evals/thresholds.json`; skipped without both
  prerequisites.
- `tests/test_quality_workflow.py` pins the new workflow as data (triggers,
  jobs, commands, node24 majors, no push trigger).

## Non-goals

- No mutation/performance job in `.github/workflows/ci.yml`; the main graph and
  image promotion stay untouched.
- No live-LLM job wiring (still manual/opt-in via `RAG_LIVE_LLM=1`).
- No threshold tweak; `evals/thresholds.json` values stay as they are.

## Design

- Workflow jobs run on `ubuntu-latest`; no Docker needed.
- Mutmut runs on Linux (the package refuses native Windows). `[tool.mutmut]`
  config selects only the decision-logic source files and the hermetic test
  suite; the mutation job is allowed to run long (workflow_dispatch/schedule).
- Performance tests stay in the default suite too (marker does not deselect
  them) and the new job runs the same subset with `-m performance`.
- Golden threshold test sets `DATABASE_URL` from `TEST_DATABASE_URL` (in-process
  settings), forces `LLM_FAKE=true`, and calls `evals.run.parse_args([])` +
  `evals.run.run(args)`; asserts `gate.passed` and that failures list is empty.
- Alternative rejected: add the jobs to `ci.yml` — a mutation run on every push
  is slow and would block the image gate the user asked to stay fast.

## Contract

```text
.github/workflows/quality.yml
on: [workflow_dispatch, schedule: cron weekly]
jobs:
  performance: pytest -q -m performance
  mutation:    mutmut run (configured decision-logic scope)

pytest markers: performance (registered)
tests/evals/test_golden_thresholds.py: @real_data @postgres (skipped without
  snapshot + TEST_DATABASE_URL)
```

## Tests

- `tests/test_quality_workflow.py`: workflow exists/valid YAML; `on` has
  `workflow_dispatch` and `schedule` and no `push`/`pull_request`; jobs
  `performance` and `mutation`; commands contain `pytest -q -m performance` and
  `mutmut run`; actions are the pinned node24 majors; permissions read-only;
  concurrency cancel-in-progress.
- `tests/performance/test_call_counts.py` carries `pytestmark =
  pytest.mark.performance` (existing tests still run in the default suite).
- `tests/evals/test_golden_thresholds.py`: skipped in the hermetic suite
  (markers), collected with the right markers.
- Config tests: placeholder/README rows for `performance` marker and mutmut
  config exist; docs links green.
- Mutation/performance jobs themselves cannot run on Windows; pinned as data.

## Verification

Implemented 2026-12-29. Targeted commands run from the repository root:

- `uv run pytest -q tests/test_quality_workflow.py tests/test_ci_workflow.py tests/evals/test_golden_thresholds.py tests/performance/test_call_counts.py`
  → `23 passed, 1 skipped in 0.46s` (exit 0). The skip is
  `tests/evals/test_golden_thresholds.py`: `needs TEST_DATABASE_URL (Postgres+pgvector)`
  (marker skip from `tests/conftest.py`; no `TEST_DATABASE_URL` on this host).
- `uv run ruff check --no-cache tests/test_quality_workflow.py tests/evals/test_golden_thresholds.py tests/performance/test_call_counts.py`
  → `All checks passed!` (exit 0).
- `docker compose config --quiet` → exit 0 (no container file changed).
- mutmut config reader check:
  `uv run python -c "import mutmut.configuration as c; print(c._config_reader()('source_paths', []), c._config_reader()('pytest_add_cli_args_test_selection', []))"`
  → the seven decision-logic `source_paths` and `['tests']`; `c._load_config()`
  loads without error. The reader reads `[tool.mutmut]` in `pyproject.toml`
  (not `setup.cfg`) when `pyproject.toml` exists.
- mutmut 3.8.1 CLI (`mutmut/__main__.py`): `run` and `results` exist;
  `results` is `@click.option("--all", default=False)` with no `is_flag`, so the
  value is required — `--all true` parses, bare `--all` exits 2 (verified on the
  installed click 8.5.1). The workflow uses `mutmut results --all true`.

Not run here: the full `uv run pytest -q` suite and `uv run ruff check --no-cache .`
(sibling workers were editing other files in the same checkout; the orchestrator
runs the full suite once all workers land); a real GitHub Actions dispatch of
`quality.yml` (no remote run from this host); real mutmut execution on Windows
(unsupported; Linux job); `tests/evals/test_golden_thresholds.py` against a live
Postgres corpus (`TEST_DATABASE_URL` unset).

## Follow-ups

- Dispatch `quality.yml` once on GitHub and record the first performance and
  mutation results in the spec verification.
