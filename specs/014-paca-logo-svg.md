# 014 — Final PACA logo converted to SVG and wired into the UI

- **Status:** Implemented
- **Date:** 2026-12-29
- **Scope:** `mockups/logos/PACA Logo.jpeg` (user-supplied master), `ui/paca-logo.svg`, `ui/paca-emblem.svg`, `ui/paca-favicon.svg` (new), `ui/index.html`, `ui/app.css`, `ui/app.js`, `src/customs_rag/ui_server.py` (SVG MIME), `tests/unit/test_product_name.py`, `tests/unit/test_ui_server.py`, `docs/architecture.md`, `docs/operations.md`, `docs/decisions.md`, `specs/README.md`, `AGENTS.md`, `rules/qa.md`
- **Supersedes / Superseded by:** — (replaces the text `PACA` mark of spec 013 with the user-approved logo; no API change)

## Problem

The user chose the final PACA logo (a globe with the Americas, a plane taking
off, a container ship and the wordmark PACA with a gold triangle in the last A)
and supplied it as `mockups/logos/PACA Logo.jpeg` (1275×822). They asked for it
converted to SVG and added to the project so it shows on the home screen and in
the web page header. The UI previously used a plain text `PACA` mark (spec 013)
and no favicon.

## Goals

- Vector copies of the approved logo exist in `ui/` and are what the browser
  loads: the full lockup for the home screen, the emblem (globe + plane + ship)
  for the top-bar header and a square favicon.
- The home screen (Customs Helper empty state) shows the full PACA logo.
- The web page header shows the emblem instead of the text mark; the favicon is
  the emblem on a white rounded plate.
- `customs_rag.ui_server` serves `.svg` as `image/svg+xml` with `Cache-Control:
  no-store`, like the other UI assets.
- No change to API, copy, behaviour or the frozen mockups.

## Non-goals

- No change to the data, endpoints, prompts or copy.
- No re-tracing of the user's original artwork by hand: the SVG is a traced
  vectorization of the supplied JPEG, colours quantized to navy `#0A2A52` and
  gold `#C89A3F` (plus white/pale shading).
- The earlier 5 round-1/round-2 proposals stay in `mockups/logos/` untouched.

## Design

- **Vectorization** — `vtracer` (spline tracing of the JPEG) produced an SVG of
  74 paths; colours were quantized to the logo's navy and gold, and the
  full-canvas background path was dropped so the art is transparent and works on
  light and dark UI surfaces. Two crops:
  - `ui/paca-logo.svg` — full logo, `viewBox="0 0 1275 822"` (74 paths).
  - `ui/paca-emblem.svg` — emblem only, `viewBox="0 0 1017 545"` (66 paths).
  - `ui/paca-favicon.svg` — `viewBox="0 0 128 128"`, emblem scaled onto a white
    rounded plate (favicon needs an opaque readable tile).
- **Header** — `ui/index.html` `.brand-mark` now contains
  `<img src="./paca-emblem.svg" ...>`; the mark tile is white (the art is navy,
  so it needs a light tile on both themes) and 56×42; `ui/app.css` `.brand-mark`
  and a new `.brand-mark img` rule. The text `PACA` title and full-name subtitle
  stay (spec 013).
- **Home screen** — `renderChat()` in `ui/app.js` prepends
  `<img class="chat-empty-logo" src="./paca-logo.svg" ...>` to the empty-state
  message; `ui/app.css` `.chat-empty-logo` (220 px wide, white padded tile).
- **Favicon** — `ui/index.html` `<link rel="icon" href="./paca-favicon.svg"
  type="image/svg+xml">` replaces the empty `data:,` placeholder.
- **Static server** — `MODULE_MIME_TYPES` gains `.svg: "image/svg+xml"`.
- Alternative rejected: keeping the traced background rect — it breaks on the
  dark theme; alternative rejected: embedding the raster JPEG — the user asked
  for SVG.
- Source JPEG kept at `mockups/logos/PACA Logo.jpeg`; `mockups/` is not copied
  into the Docker image (`.dockerignore`), the `ui/*.svg` files are.

## Contract

```text
ui/paca-logo.svg      → served at /paca-logo.svg, image/svg+xml, no-store
ui/paca-emblem.svg    → header mark
ui/paca-favicon.svg   → browser tab icon
GET / (ui/index.html) → <link rel="icon" href="./paca-favicon.svg" type="image/svg+xml">
                        <div class="brand-mark"><img src="./paca-emblem.svg" ...></div>
```

## Tests

- `tests/unit/test_product_name.py`: header uses the emblem image; favicon link
  points to the SVG; the three logo files exist; the empty state in `ui/app.js`
  includes the `chat-empty-logo` image.
- `tests/unit/test_ui_server.py`: `.svg` served with `image/svg+xml` and
  `Cache-Control: no-store`.
- Visual check (headless Chromium against `customs_rag.ui_server` serving
  `ui/`): mark `naturalWidth` 1017, home logo `naturalWidth` 1275, both loaded,
  no asset 404s; screenshots reviewed.

## Verification

Run 2026-12-29 on Windows, Python 3.14.3:

- `uv run pytest -q` → **550 passed, 8 skipped** (549 before the new SVG test).
- `uv run pytest -q tests/unit/test_product_name.py tests/unit/test_ui_server.py` → green.
- `uv run pytest -q tests/test_docs_links.py` → 33 passed.
- `uv run pytest -q -m smoke` → 8 passed.
- `uv run ruff check --no-cache .` → All checks passed!
- Headless Chromium, `customs_rag.ui_server` serving `ui/`: header emblem
  loaded (`naturalWidth` 1017), home screen logo loaded (`naturalWidth` 1275),
  `/paca-logo.svg` and `/paca-favicon.svg` returned 200 `image/svg+xml`;
  screenshots show the emblem in the top bar and the full logo centred on the
  empty chat. The only console errors were the API being offline locally
  (`ERR_CONNECTION_REFUSED`), expected in this static check.

Not verified: the running compose stack (not rebuilt this session); `@ui`
Playwright smoke (skipped without `PLAYWRIGHT_UI=1`); a dark-theme render of the
home logo beyond the white-tile framing.

## Follow-ups

- The traced SVG is a vectorization of a JPEG, not a hand-redrawn master; a
  designer can refine nodes later. The user-supplied JPEG remains the reference.
- If the winning logo changes, replace `ui/paca-*.svg` and the tests keep
  passing.
