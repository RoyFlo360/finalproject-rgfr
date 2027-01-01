# 013 — Product name: PACA — Product Analysis & Classification Agent

- **Status:** Implemented
- **Date:** 2026-12-29
- **Scope:** `src/customs_rag/shared/product.py` (new), `src/customs_rag/__init__.py`, `src/customs_rag/api/main.py`, `src/customs_rag/ui_server.py`, `ui/index.html`, `ui/app.css`, `ui/api.js`, `evals/run.py`, `tests/unit/test_product_name.py` (new), `tests/ui/steps/test_ui_smoke.py`, `README.md`, `AGENTS.md`, `plan.md`, `NOTICE`, `docs/README.md`, `docs/architecture.md`, `docs/operations.md`, `docs/glossary.md`, `docs/decisions.md`, `specs/README.md`, `rules/qa.md`, `mockups/logos/index.html`
- **Supersedes / Superseded by:** — (names the product; no API schema, status code or default changes)

## Problem

The web UI, the OpenAPI document and the docs still call the product «Estación de
Clasificación» / «RGFR» (the mockup-era working title). The user decided the
product is named **PACA — Product Analysis & Classification Agent** (2026-12-29)
and asked for the name to appear in the tool and in the documentation.

## Goals

- The browser title, the top-bar lockup and the stylesheet header show **PACA**
  with the expansion «Product Analysis & Classification Agent».
- The OpenAPI `info.title` is `PACA — Product Analysis & Classification Agent`
  and the description names PACA.
- A single source of truth for the three strings lives in
  `src/customs_rag/shared/product.py` (`PRODUCT_NAME`, `PRODUCT_FULL_NAME`,
  `PRODUCT_DISPLAY_NAME`), re-exported from the package root.
- Docs and the round-2 logo gallery wordmark use PACA.

## Non-goals

- No rename of the Python package (`customs_rag`), the distribution name
  (`customs-rag`), the Docker image tag (`customs-rag:local`), the GHCR image
  path (`ghcr.io/royflo360/finalproject-rgfr`) or any import path. Those are
  internal identifiers pinned by tests and CI, not user-facing copy.
- No change to the API contract, error messages, disclaimer, prompts or answer
  fields. No change to which logo concept wins; the user is still reviewing.

## Design

- **Constants module** — `src/customs_rag/shared/product.py`:
  `PRODUCT_NAME = "PACA"`, `PRODUCT_FULL_NAME = "Product Analysis & Classification Agent"`,
  `PRODUCT_DISPLAY_NAME = f"{PRODUCT_NAME} — {PRODUCT_FULL_NAME}"`. Imported by
  `src/customs_rag/__init__.py` and `src/customs_rag/api/main.py`; no I/O.
- **OpenAPI** — `create_app()` sets `title=PRODUCT_DISPLAY_NAME` and a description
  that opens with `PACA (Product Analysis & Classification Agent).`.
- **UI** — `ui/index.html` `<title>`, `.brand-mark` (PACA), `.brand-title` (PACA)
  and `.brand-sub` (`Product Analysis &amp; Classification Agent · apoyo a la
  revisión humana · LIGIE 2022`). `ui/app.css` `.brand-mark` font size drops to
  10 px so the 4-letter mark fits the 42 px tile; stylesheet header comment
  names PACA.
- **CLI descriptions** — `ui_server.py` and `evals/run.py` argparse descriptions
  say PACA instead of customs-rag.
- **Docs** — README title, AGENTS §1, plan header, NOTICE project line,
  docs/README, docs/architecture, docs/operations (Web UI), docs/glossary (new
  **PACA** row), docs/decisions (spec row + log entry), specs/README, and the
  round-2 logo gallery wordmark/sub in `mockups/logos/index.html`.
- Alternative rejected: changing only the `<title>` — the visible lockup is what
  users read, so the mark, title and subtitle must agree.
- Alternative rejected: renaming the package/distribution — a release and CI
  change (image tag, GHCR path, lockfile) with no user-visible benefit.

## Contract

```text
ui/index.html  <title>PACA — Product Analysis & Classification Agent</title>
               .brand-mark  = PACA
               .brand-title = PACA
               .brand-sub   = Product Analysis & Classification Agent · apoyo a la revisión humana · LIGIE 2022
GET /openapi.json  info.title == "PACA — Product Analysis & Classification Agent"
                   info.description starts with "PACA (Product Analysis & Classification Agent)."
```

No route, status code or payload field changes.

## Tests

- Unit (`tests/unit/test_product_name.py`): constants values and display-name
  composition; `ui/index.html` title, brand-mark, brand-title, brand-sub contain
  PACA and its expansion, and the old «Estación de Clasificación» / «RGFR»
  strings are gone; `ui/app.css` header comment names PACA.
- Contract (`tests/unit/test_product_name.py`): `GET /openapi.json` `info.title`
  equals `PRODUCT_DISPLAY_NAME` and `info.description` contains PACA.
- UI smoke (`tests/ui/steps/test_ui_smoke.py`): page title contains `PACA`.
- BDD feature unchanged (no scenario asserted the old title).
- No mutation scope (no decision logic).

## Verification

Run 2026-12-29 on Windows, Python 3.14.3:

- `uv run pytest -q tests/unit/test_product_name.py` → `6 passed`.
- `uv run pytest -q tests/unit/test_product_name.py tests/unit/test_ui_prefs.py tests/contract/` → `50 passed`.
- `uv run pytest -q` → **547 passed, 8 skipped** (541 baseline + 6 new tests).
- `uv run pytest -q tests/test_docs_links.py` → 33 passed.
- `uv run pytest -q -m smoke` → 8 passed.
- `uv run ruff check --no-cache .` → All checks passed!
- Headless Chromium render of `ui/index.html`: page title `PACA — Product Analysis & Classification Agent`; `.brand-mark` text `PACA` (42×42 box); `.brand-title` `PACA`; `.brand-sub` `Product Analysis & Classification Agent · apoyo a la revisión humana · LIGIE 2022`.
- Headless Chromium render of `mockups/logos/index.html`: gallery title and wordmark show `PACA` / `Product Analysis & Classification Agent`; no `Estación de Clasificación` / `RGFR` left in the gallery.

Not verified: `@ui` Playwright smoke (skipped without `PLAYWRIGHT_UI=1`); the
running compose stack (the CSS box is unchanged and the headless render of
`ui/index.html` shows the 4-letter mark inside the 42 px tile).

## Follow-ups

- If the user later wants the internal identifiers renamed too (`customs_rag`
  package, `customs-rag` distribution/image tag, GHCR path), that is a separate
  spec with a lockfile, CI and Docker change.
- Logo choice pending: the gallery wordmark shows PACA; the winning symbol will
  replace the `PACA` text mark when selected.
