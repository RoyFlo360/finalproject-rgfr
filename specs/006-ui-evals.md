# 006 — JS web UI (M10) and golden-set evals (M9)

- **Status:** Implemented
- **Date:** 2026-12-24
- **Scope:** `ui/**`, `tests/ui/**`, `evals/**`, `tests/evals/**`, `docs/contract/ui-consumed-routes.json`, `scripts/check_contract.py`
- **Supersedes / Superseded by:** —

## UI

`ui/index.html` + `ui/app.css` + `ui/app.js` + `ui/api.js` — vanilla ES modules,
no build step, Spanish copy. Derived from `mockups/05-estacion-v2.html` and
`mockups/v2/app.css` (copy the visual system; the mockup files stay frozen).
Behaviour: two tabs (Customs Helper / Admin Panel, ARIA tablist), chats sidebar
(last 7 days from `GET /v1/conversations?days=7`, grouped Hoy/Ayer/dd/mm),
`+ Nuevo chat` (`POST /v1/conversations`), composer with 10-visible-char inline
error «La consulta debe tener al menos 10 caracteres», consult via
`POST /v1/conversations/{id}/messages` with `idempotency_key`,
answer card Design C «Pestañas» (`Resumen`/`Ruta (n)`/`Candidatos (n)`;
Citaciones dropdown always visible below tabs; candidates `Score: 91%` integer;
contributions left-aligned; footer disclaimer full-width; no «Revisión humana:
pendiente»; confidence bands ≥75 green, 50–74 yellow, <50 red + blinking ⚠),
newest consult expanded, older ones collapsed with confidence chip left,
`Clasificación · <tema>: <consulta>` title, description right, 34×34 chevron;
costs panel from stored messages (`generation` block: `tokens_in`,
`tokens_out`, `cost_usd`), toggled from Admin Panel preference (persisted in
`localStorage`); dark/light toggle persisted; Admin Panel: active snapshot
(`GET /v1/snapshot`), upload dropzone + mode + `POST /v1/ingest` + 8 numbered
stages with arrows from `GET /v1/ingest/{id}` polling, run report
(rows/chunks/quarantined/duration), run history (`GET /v1/ingest?limit=20`);
off-topic and short-query 422 errors rendered inline (not as answer cards);
`API_BASE` = `http://localhost:8000` (override via `?api=` or
`window.CUSTOMS_API_BASE`).

`docs/contract/ui-consumed-routes.json`: list of `{method, path}` consumed by
the UI; `scripts/check_contract.py` asserts each exists in the OpenAPI schema
of `create_app()` (no server, no network).

## Evals (M9)

`evals/golden_set.json`: ≥50 cases `{id, query, expected_codes: [...], category}`,
hand-labelled from the real snapshot (codes verified to exist in DuckDB via
`@real_data` test). `evals/run.py`: in-process TestClient (FakeLLM by default;
`--http` and `--live-llm` flags), `--limit`, `--output report.json`; metrics:
recall@k (k=5), MRR, top-1/top-3 code accuracy, abstention precision, citation
coverage. Thresholds in `evals/thresholds.json` (recall@5 ≥ 0.80, top-3 ≥
0.70, citation coverage ≥ 0.95) gated by `tests/evals/test_golden_thresholds.py`
(marked `@real_data` and `@postgres`, skipped without a live store).

## Tests

- `tests/contract/test_route_contract.py`: route contract JSON ⊂ OpenAPI.
- `tests/ui/features/*.feature` + Playwright steps (marked `@ui`, skipped when
  Playwright is not installed or the server is not running).
- `tests/evals/test_golden_set.py`: golden set shape, codes exist in snapshot
  (`@real_data`), no duplicate ids.

## Verification

Verified on 2026-12-24 (commit `62c205b`): Python 3.14.3, uv 0.12.10, local
Postgres 16.2 + pgvector 0.6.2 at `127.0.0.1:55432`.

| Command | Result |
| --- | --- |
| `uv run ruff check .` | All checks passed! |
| `uv run pytest -q` | 498 passed, 7 skipped (opt-in only; the 2 `@ui` tests are skipped without `PLAYWRIGHT_UI=1`) |
| `uv run pytest -q -m smoke` | 8 passed |
| `uv run python scripts/check_contract.py` | OK: all 11 UI-consumed routes are declared in the OpenAPI schema. |
| `node --check ui/api.js` and `node --check ui/app.js` | clean (syntax check) |

UI: verified earlier with headless Chrome against a stub API — tabs,
short-query inline error, Design C card (Resumen/Ruta/Candidatos, Citaciones
below tabs, integer Score, 80% band colors), collapse of older consults,
off-topic inline notice, abstained/no_evidence states, dark/light, costs
toggle, Admin snapshot/stages/ingest polling.

Evals: the golden set holds 86 hand-labelled cases; `tests/evals/test_golden_set.py`
tests shape and snapshot codes (`@real_data`). The threshold gate
(`tests/evals/test_golden_thresholds.py`, `@real_data` + `@postgres`) was not
run in the reported evidence; the Playwright UI suite was not executed.

Not verified: a GitHub Actions run; a Playwright run of the `@ui` suite
(which needs a running server); the golden-set threshold run.

