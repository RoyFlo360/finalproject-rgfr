# 012 — UI static server sends `Cache-Control: no-store` (stale `app.js` hid the «Probar ejemplo» chips)

- **Status:** Implemented
- **Date:** 2026-12-27
- **Scope:** `src/customs_rag/ui_server.py` (new), `docker-compose.yml` (`web` command), `.github/workflows/ci.yml` (`ui-smoke` serve step), `tests/unit/test_ui_server.py` (new, includes the compose and CI pins), `README.md`, `docs/README.md`, `docs/architecture.md`, `docs/operations.md`, `docs/decisions.md`, `rules/README.md`, `rules/qa.md`, `specs/README.md`, `AGENTS.md`
- **Supersedes / Superseded by:** supersedes the `python -m http.server` serve command of spec 011 (static serving only; the CI job graph is unchanged)

## Problem

The user enabled «Mostrar «Probar ejemplo» en Customs Helper» in the Admin Panel:
the switch painted ON, but the «Probar ejemplo» chips never appeared over the
chat.

Evidence collected on 2026-12-27 against the running stack
(`http://localhost:8501`):

1. The served files were current: `app.js` sha256
   `BB689A68…` matched disk, `index.html` contained
   `data-toggle-demo-chips` and `<div class="demo-chips" data-demo-chips hidden>`.
2. In a clean browser profile the toggle works: click → `hidden=false`,
   `display: flex`, `localStorage['customsRagUi.v1']` stores
   `{"showDemoChips":true}`, survives reload.
3. `python -m http.server` (`SimpleHTTPRequestHandler`) sends `Last-Modified`
   but **no `Cache-Control` and no `ETag`**. Without explicit freshness a
   browser applies heuristic caching and keeps the ES modules it already has.
4. Reproduced the failure: serving the current `ui/` with the pre-spec-008
   `app.js` (from `045dd65`, no demo-chip listener) on `127.0.0.1:8599`, one
   click on the new switch sets `checked=true` and the switch turns purple
   through the `:checked` CSS rule alone, while `[data-demo-chips]` stays
   `hidden` and nothing is stored. That is exactly the reported screenshot.
5. Reproduced the caching mechanism: after `app.js` changed on disk (fresh
   mtime) the browser kept executing the cached module on reload.

So the UI code was correct; the static server let browsers pair a fresh
`index.html` with a stale `app.js`.

## Goals

- Every response from the UI static server carries `Cache-Control: no-store`.
- Conditional requests (`If-Modified-Since`, `If-None-Match`) never produce a
  `304` that resurrects a cached asset; the full body is returned.
- `docker-compose.yml` (`web`) and the CI `ui-smoke` job serve the UI with this
  server instead of `python -m http.server`.
- Tests pin the header, the conditional-request behaviour, and both call sites.

## Non-goals

- No content-hashed asset filenames and no build step (the UI stays vanilla ES
  modules, spec 006).
- No change to the API, CORS, or any UI behaviour; `ui/app.js` and
  `ui/index.html` are unchanged.
- No change to the CI job graph of spec 011.

## Design

New module `src/customs_rag/ui_server.py`:

- `NoStoreRequestHandler(SimpleHTTPRequestHandler)` overrides `end_headers()` to
  append `Cache-Control: no-store`, and `send_head()` to drop the conditional
  request headers before delegating to the stdlib, so the file is always sent
  whole. `extensions_map` pins `.js`/`.mjs` to `text/javascript` and `.css` to
  `text/css` so module MIME never depends on the host's `/etc/mime.types`.
- `make_server(directory, bind="0.0.0.0", port=8501)` builds a
  `ThreadingHTTPServer`; `main(argv)` parses `--port`, `--bind`, `--directory`
  and serves forever. `python -m customs_rag.ui_server --port 8501 --directory /srv/app/ui`
  replaces `python -m http.server` in compose and CI.

Alternatives rejected:

- **Tell users to hard-refresh.** Not a mechanism; the bug returns on every
  deploy that touches a module.
- **`?v=` query on the `index.html` tags.** Manual and drifts; it went stale
  exactly like the cached file did.
- **Content-hashed filenames.** Requires a build step the project rejected in
  spec 006.
- **`Cache-Control: no-cache` only.** Forces revalidation but still allows
  storing; `no-store` is the stronger, simpler rule for a local single-user UI
  served from local files.

## Contract

```text
python -m customs_rag.ui_server --port 8501 --bind 0.0.0.0 --directory /srv/app/ui

GET /            → 200, text/html,   Cache-Control: no-store
GET /app.js      → 200, text/javascript, Cache-Control: no-store
GET /missing.js  → 404,               Cache-Control: no-store
GET /app.js (If-Modified-Since: future) → 200 with the full body (never 304)
```

Defaults: `--port 8501`, `--bind 0.0.0.0` (CI passes `--bind 127.0.0.1`),
`--directory ui`.

## Tests

- Unit / TDD tests: `tests/unit/test_ui_server.py` — every response (HTML, JS,
  root path) is `Cache-Control: no-store`; a conditional request still returns
  the full body with 200; a missing file returns 404; `docker-compose.yml`
  `web` command uses `customs_rag.ui_server`.
- BDD feature(s): none new; the UI feature file is unchanged.
- Contract / security / performance tests: `tests/unit/test_ui_server.py`
  pins the `docker-compose.yml` `web` command and the `ui-smoke` CI serve step
  to `customs_rag.ui_server`.
- Mutation scope: none (no decision logic).

## Verification

Run 2026-12-27 on Windows (Python 3.14.3), compose stack rebuilt (`docker compose
up -d --build web`, four services healthy):

- `uv run pytest -q tests/unit/test_ui_server.py` → 9 passed (no-store on `/`,
  `/index.html`, `/app.js`; `text/javascript` MIME; conditional request still
  200 with full body; 404 also `no-store`; compose and CI serve commands).
- `uv run pytest -q tests/test_ci_workflow.py tests/test_docker_setup.py` → 33
  passed together with the new module.
- `uv run ruff check --no-cache .` → `All checks passed!`
- `uv run pytest -q` → `541 passed, 8 skipped` (8 opt-in: 6 `@postgres`, 2 `@ui`).
- `uv run pytest -q -m smoke` → `8 passed`.
- `uv run pytest -q tests/test_docs_links.py` → `33 passed`.
- `uv run python scripts/check_contract.py` → `OK: all 11 UI-consumed routes…`
- `docker compose config --quiet` → exit 0.
- `PLAYWRIGHT_UI=1 UI_BASE_URL=http://localhost:8501 uv run pytest -q -m ui` →
  `2 passed` (headless Chromium, rebuilt container).
- Loopback check of `make_server('ui')` (same code path as the unit tests)
  against the real `ui/`: every asset `200 | no-store`, `app.js`
  `text/javascript` 51176 bytes, conditional `If-Modified-Since: 2099`
  request → `200 | no-store` full body, `/nope.js` → `404 | no-store`.
- Rebuilt `web` container on `http://localhost:8501`: `/`, `/app.js`,
  `/app.css`, `/prefs.js` all `200` with `Cache-Control: no-store`; all four
  compose services healthy.

Not verified: a real user browser that cached `app.js` under the old server
until its heuristic freshness expires (see Follow-ups); the reproduction of the
bug used the pre-008 `app.js` on `127.0.0.1:8599` (switch purple, chips
`hidden`), not the user's profile.

## Follow-ups

- Browsers that cached `app.js` under the old server keep that entry until its
  heuristic freshness expires; the first revalidation after this change returns
  the full body with `no-store` and the cache is not reused again.
- If the UI ever gains a build step, content hashing can replace `no-store`.
