# 027 — Reranker startup prefetch and download status in the UI

- **Status:** Implemented
- **Date:** 2027-01-01
- **Scope:** `src/customs_rag/retrieval/rerank.py`, `src/customs_rag/api/main.py`, `src/customs_rag/api/routers/rerank.py` (new), `src/customs_rag/shared/dependencies.py`, `ui/index.html`, `ui/app.js`, `ui/api.js`, `ui/rerank-view.js` (new), `docs/contract/ui-consumed-routes.json`, `tests/unit/test_rerank.py`, `tests/integration/test_rerank_status_api.py` (new), `tests/ui/js/rerank_view.test.mjs` (new), `tests/unit/test_ui_answer_view.py`, `tests/contract/test_openapi_routes.py`, `docs/operations.md`, `docs/retrieval.md`, `docs/architecture.md`, `docs/decisions.md`, `rules/qa.md`, `specs/README.md`, `AGENTS.md`
- **Supersedes / Superseded by:** extends spec 026 (reranker activation) — the model weights are cached in the `hf_cache` volume but the first rerank after a cache miss still downloaded them on the request path

## Problem

`CrossEncoderReranker._get_model()` loads the model lazily on the first rerank
call. On a fresh `hf_cache` volume the first classification request therefore
pays the ~470 MB download and model load synchronously (the request stalls for
tens of seconds), and there was no way to see whether the model was already
downloaded or still downloading.

## Goals

- Warm the model in the background at API startup, in parallel with the other
  startup work (auto-ingest, migrations done by the entrypoint), so the first
  user request finds the weights cached and the model loaded.
- Expose the live state as `GET /v1/rerank/status`
  (`enabled`, `model`, `state`, `progress`, `downloaded_bytes`, `total_bytes`,
  `detail`) with states `disabled | pending | downloading | ready | unavailable`.
- Show that state in the Admin Panel (a "Reranker (cross-encoder)" card) and
  poll while the model is `pending`/`downloading`, so the user sees "already
  downloaded" or the download percent.
- Keep the hermetic suite free of downloads: prefetch is skipped under
  `LLM_FAKE=true` (all tests) and when `RERANK_ENABLED=false`.

## Non-goals

- Downloading the weights at image build time (the weights stay outside the
  image, cached in the `hf_cache` compose volume).
- A background downloader process outside the API (the `web` service is a
  static file server; the API is what loads the model).
- Recalibrating `evals/thresholds.json` for the active reranker (still a
  separate follow-up).

## Design

- `RerankerStatus` dataclass in `retrieval/rerank.py` (thread-safe updates via a
  module lock): `state`, `model`, `downloaded_bytes`, `total_bytes`, `detail`;
  `progress = downloaded_bytes / total_bytes` when `total_bytes > 0`, else
  `None`; `as_dict()` is the endpoint payload.
- `CrossEncoderReranker` owns a `RerankerStatus` (`pending` until loaded). Its
  new `prefetch()` downloads the weights with `huggingface_hub.snapshot_download`
  using a custom `tqdm_class` (`_progress_tqdm`) that records the bytes of the
  tqdm bar whose `desc` starts with `"Downloading"` (the byte bar; the
  `"Fetching N files"` bar counts files and is ignored), then loads the model;
  `state` moves `downloading` → `ready`, and any failure marks
  `unavailable` (with `detail = <ExceptionType>`) and is logged
  (`reranker_prefetch_failed`) — never raises. `rerank()` itself also catches a
  load/predict failure, marks `unavailable` and returns the fused order.
- `build_reranker` returns `NoopReranker` with a `RerankerStatus` of
  `disabled` (feature off) or `unavailable` (import failure, `detail=ImportError`).
- `api/main.py` lifespan: when `RERANK_ENABLED` and not `LLM_FAKE`, spawn
  `asyncio.create_task(_prefetch_reranker(settings))` (the call runs in
  `asyncio.to_thread`) and cancel it on shutdown, mirroring `_auto_ingest`.
- `shared/dependencies.py::get_reranker_status()` returns `get_reranker().status`;
  the router (`api/routers/rerank.py`, `GET /v1/rerank/status`) resolves it via
  `resolve(get_reranker_status)` (the `api` layer never imports `retrieval`).
- UI: `ui/rerank-view.js` pure helpers (`rerankStatusText`, `rerankProgressPct`,
  `rerankIsBusy`), `ui/api.js::getRerankStatus`, `ui/app.js` renders the card on
  load and on the Admin tab and re-polls every `POLL_INTERVAL_MS` while busy;
  `ui/index.html` adds the card in the Admin Panel.
- Contract: the new route is added to `docs/contract/ui-consumed-routes.json`,
  `tests/contract/test_openapi_routes.py::DOCUMENTED_ROUTES`; the "11 UI-consumed
  routes" wording in `docs/architecture.md`, `docs/operations.md` and
  `rules/qa.md` becomes 12.

## Verification

- `uv run ruff check --no-cache .` → All checks passed.
- `uv run pytest -q` → **871 passed, 9 skipped** (includes the new
  `tests/integration/test_rerank_status_api.py` cases and the rerank status /
  prefetch unit tests in `tests/unit/test_rerank.py`).
- `node --test tests/ui/js/rerank_view.test.mjs` → 3 passed; `node --check`
  on `ui/app.js`, `ui/api.js`, `ui/rerank-view.js` → ok.
- `uv run python scripts/check_contract.py` → OK: all 12 UI-consumed routes are
  declared in the OpenAPI schema.
- **Not verified:** live download progress against a fresh `hf_cache` volume on
  the compose stack (host cache already had the weights); the UI card against
  the running compose stack.
