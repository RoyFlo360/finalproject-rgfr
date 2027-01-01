# 008 — Generation output cap 3000 and «Probar ejemplo» behind an interface preference

- **Status:** Implemented
- **Date:** 2026-12-27
- **Scope:** `src/customs_rag/shared/config.py`, `ui/index.html`, `ui/app.js`, `ui/prefs.js`, `ui/app.css`, `tests/unit/test_config.py`, `tests/unit/test_query_processing.py`, `tests/integration/test_classify_api.py`, `tests/unit/test_ui_prefs.py`, `tests/ui/js/prefs.test.mjs`, `docs/operations.md`, `docs/technologies.md`, `docs/architecture.md`, `docs/decisions.md`, `rules/security.md`, `specs/README.md`, `AGENTS.md`
- **Supersedes / Superseded by:** supersedes the `LLM_MAX_OUTPUT_TOKENS=2000` default recorded in spec 002; the API contract is unchanged

## Problem

1. The classification generation call uses `LLM_MAX_OUTPUT_TOKENS` (default
   `2000`). A long grounded answer (summary, steps, citations, missing
   evidence) can exceed the cap; raising the default to `3000` leaves headroom
   for the structured JSON without changing the schema or the reformulation
   cap (`min(1024, LLM_MAX_OUTPUT_TOKENS)` stays `1024`).
2. The Customs Helper always shows the «Probar ejemplo: Alta 84 % / Media 62 % /
   Baja 38 %» chips (`.demo-chips`, `ui/index.html`). They are demo affordances,
   not part of the core workflow, and the Admin Panel has no way to hide them.
   The user asked for them to live in «Preferencias de la interfaz» behind a
   toggle that is **off by default**: enabled → chips are shown and usable;
   disabled → chips are hidden.

## Goals

- `Settings.LLM_MAX_OUTPUT_TOKENS` default is `3000`; the classification call
  passes `settings.LLM_MAX_OUTPUT_TOKENS`; reformulation stays capped at
  `min(1024, LLM_MAX_OUTPUT_TOKENS)`.
- «Preferencias de la interfaz» gains a second option,
  «Mostrar «Probar ejemplo» en Customs Helper», with a switch that is **off by
  default**.
- When off (default), the «Probar ejemplo» row is hidden; when on, it is shown
  and the existing chips behave as before.
- The preference is persisted in `localStorage` (`customsRagUi.v1`) alongside
  theme and costs visibility, and survives reload.
- Existing preferences keep their current defaults (`theme` light, show costs
  on). Old stored objects without `showDemoChips` load with the chips off.

## Non-goals

- No change to the query reformulation prompt (`prompts/query_reformulation/v1/user.j2`);
  its working-tree edit is left untouched.
- No change to the scope gate, the corpus lexicon or the classification
  contract.
- No new API endpoint or server-side preference store.

## Design

- **Config** — `LLM_MAX_OUTPUT_TOKENS: int = Field(default=3000, gt=0)` in
  `src/customs_rag/shared/config.py`. Both LLM call sites already read the
  setting: classification uses it directly (`service.py`), reformulation uses
  `min(1024, settings.LLM_MAX_OUTPUT_TOKENS)` (`query_processing.py`), so the
  reformulation behavior is unchanged.
- **UI preference module** — new DOM-free `ui/prefs.js` exports
  `prefsFromStored(stored)` and `prefsForSave(state)` so the defaults are unit
  testable with `node --test` (no browser):
  - `prefsFromStored(null)` → `{theme: 'light', showCosts: true, showDemoChips: false}`;
  - `showDemoChips` is `true` only when stored value is literally `true`;
  - `showCosts` keeps its old default (`!== false`) for backward compatibility;
  - `prefsForSave` serializes `theme`, `showCosts`, `showDemoChips`.
- **app.js** — `state.demoChipsVisible = false`; `loadPrefs` reads via
  `prefsFromStored`; `savePrefs` writes via `prefsForSave`;
  `applyDemoChipsPref()` sets `hidden` on `[data-demo-chips]` and syncs the
  `[data-toggle-demo-chips]` checkbox; called in `init()` and on checkbox
  `change`.
- **index.html** — `.demo-chips` gets `data-demo-chips hidden` (so it is
  hidden before JS runs); the preferences card gets a second
  `.pref-option` row with checkbox `data-toggle-demo-chips` (no `checked`).
- **CSS** — spacing between stacked preference options
  (`.pref-option + .pref-option { margin-top: 12px; }`); the existing
  `[hidden] { display: none !important; }` rule hides the chips because
  `.demo-chips` uses `display: flex`.

## Contract

```
GET /v1/classify (unchanged) — generation max_tokens = settings.LLM_MAX_OUTPUT_TOKENS (default 3000)
reformulation max_tokens = min(1024, settings.LLM_MAX_OUTPUT_TOKENS) (1024 with default 3000)

localStorage["customsRagUi.v1"] = {"theme": "light", "showCosts": true, "showDemoChips": false}
default when absent: showDemoChips = false (chips hidden)
```

No API schema, status code or error body changes.

## Tests

- Unit (Python): `tests/unit/test_config.py` — default `LLM_MAX_OUTPUT_TOKENS == 3000`;
  `tests/unit/test_query_processing.py` — reformulation stays at `1024` with the
  new default.
- Integration: `tests/integration/test_classify_api.py` — the classification
  call receives `settings.LLM_MAX_OUTPUT_TOKENS` (3000).
- Unit (JS): `tests/ui/js/prefs.test.mjs` — default off, only literal `true`
  enables, legacy `showCosts` default preserved, save round-trip; wrapped by
  `tests/unit/test_ui_prefs.py` (skips without `node`). Same wrapper checks
  `ui/index.html` markup: `data-demo-chips hidden`, toggle present and not
  `checked`.
- BDD/UI: the existing `|ui` smoke remains; no new Gherkin scenario required.

## Verification

Run 2026-12-27 on Windows, Python 3.14.3, compose stack rebuilt (`docker compose
up -d --build api web`):

- `uv run ruff check .` → `All checks passed!`
- `uv run pytest -q` → `517 passed, 8 skipped` (the skips are opt-in `@postgres`
  and `@ui`; 7 new tests: config default, reformulation stays 1024, generation
  cap 3000, 4 UI preference/markup tests).
- `uv run pytest -q -m smoke` → `8 passed`.
- `uv run pytest -q tests/test_docs_links.py` → `33 passed`.
- `node --test tests/ui/js/prefs.test.mjs` → 5 passed, 0 failed.
- `uv run python scripts/check_contract.py` → OK: all 11 UI-consumed routes.
- Container check: `Settings(_env_file=None).LLM_MAX_OUTPUT_TOKENS` → `3000`;
  `min(1024, ...)` → `1024`.
- Headless Playwright against `http://localhost:8501` after the rebuild: with
  no stored prefs, `[data-demo-chips]` has `hidden`, `display: none`, the
  `[data-toggle-demo-chips]` checkbox is unchecked and `[data-toggle-costs]`
  stays checked; enabling the toggle sets `display: flex`, stores
  `{"theme":"light","showCosts":true,"showDemoChips":true}` in
  `localStorage['customsRagUi.v1']`, survives a reload, and clicking
  «Alta 84 %» fills the composer with the demo query; 0 console errors.

Not verified: a live chat-LLM consult with the 3000 cap (cost-bearing; the
user runs those from the UI); `@postgres` tests (skipped without
`TEST_DATABASE_URL`); the Playwright `@ui` suite (skipped without
`PLAYWRIGHT_UI=1`).

## Follow-ups

- The query reformulation prompt question (autocomplete «para importar a México»
  vs prompt/scoping fix) is a separate decision; no prompt change here.
