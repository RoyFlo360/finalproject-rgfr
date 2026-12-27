# 011 — CI pipeline: lint gate, parallel image build, headless UI smoke, verified-image release gate

- **Status:** Implemented
- **Date:** 2026-12-27
- **Scope:** `.github/workflows/ci.yml`, `pyproject.toml` (`ui` dependency group), `tests/test_ci_workflow.py`, `docs/operations.md`, `docs/technologies.md`, `docs/architecture.md`, `docs/decisions.md`, `rules/qa.md`, `rules/testing.md`, `specs/README.md`, `AGENTS.md`, 9 test files (import-order lint fix)
- **Supersedes / Superseded by:** supersedes the single `lint-test` + `container` CI layout of spec 001

## Problem

1. CI failed on the first PR run: `uv run ruff check .` exited 1 with nine
   `I001 Import block is un-sorted or un-formatted` errors in test files
   (`tests/integration/test_ingestion_service.py`, `test_retrieval_service.py`,
   `tests/unit/test_confidence.py`, `test_corpus_chunking.py`,
   `test_corpus_normalization.py`, `test_gir_parser.py`, `test_guardrails.py`,
   `test_llm_fake.py`, `test_rrf.py`). Locally `uv run ruff check .` passed
   because of a stale `.ruff_cache`; `uv run ruff check --no-cache .` reproduces
   CI exactly.
2. The workflow had two jobs (`lint-test` running lint + full suite + smoke in
   one, `container`). The user wants the pipeline split so that:
   - lint runs first and gates everything;
   - the full regression suite (hermetic, no LLM) runs if lint passes;
   - the backend smoke suite and the UI smoke suite run in parallel after the
     regression suite passes;
   - the Docker image builds **in parallel with the tests**, starting as soon
     as lint passes, with a unique image id per push so the artifact can be
     pulled by a dev/qa/prod server;
   - a final gate marks that image as verified only when every test job passed;
     any failure fails the workflow and the image is not promoted.

## Goals

- Fix the nine `I001` errors so the lint gate is green on a clean cache.
- Replace `.github/workflows/ci.yml` with a job graph:
  `lint` → (`image` ‖ `regression`) → (`smoke` ‖ `ui-smoke`) → `image-verified`.
- Each push builds and pushes an immutable image
  `ghcr.io/royflo360/finalproject-rgfr:sha-<full commit sha>` (different id per
  commit) as soon as `lint` is green.
- `smoke` runs the mocked-LLM backend smoke subset, the docs link check and the
  route contract check.
- `ui-smoke` runs `tests/ui/steps/test_ui_smoke.py` (marked `ui`) in **headless
  Chromium** in GitHub Actions: `uv run playwright install --with-deps chromium`
  against a static server of `ui/` on `127.0.0.1:8501`.
- `image-verified` needs `[image, regression, smoke, ui-smoke]`; only then it
  promotes the pushed image to `:verified` (and `:latest` on `main`) and writes
  the run summary. A failed test skips the gate and fails the workflow.
- Add the `ui` dependency group (`playwright>=1.49`) so CI can install the
  browser client without touching the runtime dependencies.

## Non-goals

- No change to the test code or the test markers (`@ui` still skips without
  `PLAYWRIGHT_UI=1`).
- No new application behaviour; no provider call, no real key in CI.
- No mutation/performance/live-LLM/eval jobs (still manual/scheduled).
- No deployment step: the pipeline publishes the artifact; a server pulls it.

## Design

- **Lint gate** (`lint`): checkout, `uv python install 3.14`,
  `uv sync --frozen --all-groups`, `uv run ruff check --no-cache .`. No `needs`.
- **Image build** (`image`, `needs: lint`): `docker/setup-buildx-action@v4`,
  `docker/login-action@v4` to `ghcr.io` with `GITHUB_TOKEN` (job permission
  `packages: write`), `docker/build-push-action@v7` with
  `tags: ghcr.io/royflo360/finalproject-rgfr:sha-${{ github.sha }}`,
  `push: true`, GHA build cache. Also runs `docker compose config --quiet`.
  The tag is the commit SHA, so every push has its own immutable image id.
- **Regression suite** (`regression`, `needs: lint`): `uv run pytest -q`
  (hermetic; dummy env values, no LLM). Runs in parallel with `image`.
- **Backend smoke** (`smoke`, `needs: regression`):
  `uv run pytest -q -m smoke`, `uv run pytest -q tests/test_docs_links.py`,
  `uv run python scripts/check_contract.py`.
- **UI smoke** (`ui-smoke`, `needs: regression`): sync with the `ui` group,
  `uv run playwright install --with-deps chromium`, start
  `python -m http.server 8501 --bind 127.0.0.1 --directory ui`, wait for the
  HTTP answer, then `PLAYWRIGHT_UI=1 UI_BASE_URL=http://127.0.0.1:8501
  uv run pytest -q -m ui`. Playwright launches Chromium headless by default
  (`chromium.launch()` in `tests/ui/steps/test_ui_smoke.py`). Runs in parallel
  with `smoke`.
- **Release gate** (`image-verified`, `needs: [image, regression, smoke, ui-smoke]`):
  `docker buildx imagetools create` re-tags the immutable image as `:verified`
  (and `:latest` on `refs/heads/main`) and writes the image reference to the
  job summary. If any dependency failed the job is skipped and the workflow is
  failed; the image is never promoted.
- Alternative rejected: build the image inside the final gate (the user wants
  it to build while the tests run). Alternative rejected: save the image as a
  GitHub artifact tar (a server cannot pull a tar; a registry tag is the
  deployable artifact).
- `pyproject.toml`: `[dependency-groups] ui = ["playwright>=1.49"]`; the
  lockfile is updated with `uv add --group ui`.

## Contract

```
on: push [main, final-proj-v1], pull_request, workflow_dispatch
concurrency: ci-${{ github.ref }}, cancel-in-progress: true

lint ──┬── image   (ghcr.io/royflo360/finalproject-rgfr:sha-${{ github.sha }})
       └── regression ──┬── smoke
                        └── ui-smoke   (headless Chromium, PLAYWRIGHT_UI=1)
image + regression + smoke + ui-smoke ── image-verified  (:verified, :latest on main)
```

A failed test job fails the workflow; `image-verified` is skipped; the
`:sha-<sha>` image is never tagged `:verified`/`:latest`.

## Tests

- `tests/test_ci_workflow.py` (new, hermetic, reads the workflow as YAML):
  - `lint` has no `needs`;
  - `image` and `regression` both need `lint` (image builds in parallel with
    tests);
  - `smoke` and `ui-smoke` both need `regression` (parallel);
  - `image-verified` needs `image`, `regression`, `smoke`, `ui-smoke`;
  - `image` pushes an immutable tag containing `${{ github.sha }}` and has
    `packages: write`;
  - `ui-smoke` installs Chromium (`playwright install`), sets
    `PLAYWRIGHT_UI: "1"` and runs `pytest -q -m ui`;
  - `concurrency` cancels in progress and top-level permissions stay read-only.
- Lint fix verified with `uv run ruff check --no-cache .`.

## Verification

Run 2026-12-27 on Windows (Python 3.14.3); CI graph verified as data locally and by the GitHub Actions run on the PR.

- `uv run ruff check --no-cache .` → `All checks passed!` (the nine `I001`
  errors from the first CI run are fixed; the cache-free run is what CI does).
- `uv run pytest -q` → `532 passed, 8 skipped` (9 tests in
  `tests/test_ci_workflow.py`).
- `uv run pytest -q -m smoke` → `8 passed`.
- `uv run pytest -q tests/test_docs_links.py` → `33 passed`.
- `PLAYWRIGHT_UI=1 UI_BASE_URL=http://localhost:8501 uv run pytest -q -m ui` →
  `2 passed` (headless Chromium against the running stack).
- `uv sync --frozen --all-groups` → OK with the new `ui` group
  (`playwright==1.66.1` resolved in `uv.lock`).

Not verified locally: `docker buildx` was not re-run on this host; CI itself was
verified by the GitHub Actions runs on PR #1 (see below).

### GitHub Actions follow-up (2026-12-27)

- First runs on the PR: `52135493179` (pull_request) and `52135485111` (push) →
  success; all six jobs green, including `UI smoke (headless Chromium)`.
- Five `Node.js 20 is deprecated` warnings came from the pinned action majors;
  bumped in `5a97064`: `actions/checkout@v7`, `astral-sh/setup-uv@v10.4.2`,
  `docker/setup-buildx-action@v4`, `docker/login-action@v4`,
  `docker/build-push-action@v7` (all `using: node24`).
  `tests/test_ci_workflow.py::test_actions_use_the_node24_majors` pins them.
- Runs on `5a97064`: `52137061294` (push) and `52137067035` (pull_request) →
  success; log has 0 `Node.js 20 is deprecated` lines; `image-verified` promoted
  `ghcr.io/royflo360/finalproject-rgfr:verified` from `sha-5a970641…`.

## Follow-ups

- If a protected branch is configured, require `lint`, `regression`, `smoke`,
  `ui-smoke` and `image-verified` as required status checks.
- `:verified`/`:latest` promotion assumes GHCR write access for the workflow;
  fork PRs without `packages: write` fail the `image` job by design.
