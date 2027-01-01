# 026 — Reranker activation: CPU-torch dependency group, image wiring, sigmoid calibration

- **Status:** Implemented
- **Date:** 2027-01-01
- **Scope:** `pyproject.toml`, `uv.lock`, `Dockerfile`, `docker-compose.yml`, `src/customs_rag/retrieval/rerank.py`, `tests/unit/test_rerank.py`, `tests/test_docker_setup.py`, `docs/technologies.md`, `docs/retrieval.md`, `docs/operations.md`, `docs/decisions.md`, `rules/retrieval.md`, `specs/README.md`, `AGENTS.md`
- **Supersedes / Superseded by:** extends spec 019 (reranker default-on) — the setting was already `true`; this spec makes the model actually load and gives its scores a 0..1 scale

## Problem

The reranker is configured on (`RERANK_ENABLED=true` default) but never runs:

- the API image has no `sentence_transformers` / `torch` (`docker exec api python -c "find_spec('sentence_transformers')"` → `False`);
- the API log shows one `reranker_unavailable error_type=ImportError
  model=cross-encoder/mmarco-mMiniLMv2-L12-H384-v1` — `build_reranker` caught the
  import error and used `NoopReranker`;
- the water consult's answer shows the consequence: `retrieval_similarity 0.4556`
  and `rerank_score 0.4556` are identical (the rerank component falls back to
  the similarity when `rerank_score` is `None`), and `candidates` order is pure
  RRF.

Second, the `mmarco-mMiniLMv2-L12-H384-v1` cross-encoder has a single label and
`sbert_ce_default_activation_function: torch.nn.modules.linear.Identity` (model
`config.json`), so `CrossEncoder.predict()` returns **raw logits** (~-10..10),
not probabilities. `CrossEncoderReranker.rerank` stored the logit as
`rerank_score`, and the service clamps it to 0..1 — every positive logit would
saturate to 1.0.

## Goals

- Declare the reranker as an optional dependency group `rerank`
  (`sentence-transformers>=3.0`) with **CPU-only torch** from the PyTorch CPU
  index (`[[tool.uv.index]]` `pytorch-cpu`, explicit, `torch` source pinned to
  it) so the image does not pull multi-GB CUDA libraries; `uv.lock` regenerated.
- Install the group in the API image (`uv sync --frozen --group rerank` in both
  sync layers) and cache the model weights on an `hf_cache` compose volume
  (`HF_HOME=/root/.cache/huggingface`).
- Map cross-encoder logits to 0..1 with `_sigmoid` in
  `src/customs_rag/retrieval/rerank.py` before storing `rerank_score`, keeping
  the descending sort order.
- The default hermetic suite still needs no torch: the group is optional, the
  import stays lazy, and the fake `sentence_transformers` module in
  `tests/unit/test_rerank.py` is used.

## Non-goals

- No change to the confidence rubric weights, `ABSTENTION_THRESHOLD` or bands.
- No change to the retrieval algorithm, RRF, top-k, or the model name
  (`RERANK_MODEL` unchanged).
- No mandatory dependency: `uv sync` without the group and the default test
  suite work exactly as before; without the group the adapter still degrades to
  the no-op with the `reranker_unavailable` warning.
- No threshold re-tuning in this spec (the golden-set gate is re-run separately).

## Design

- `pyproject.toml`:

  ```toml
  [dependency-groups]
  rerank = ["sentence-transformers>=3.0", "torch>=2.0"]

  [[tool.uv.index]]
  name = "pytorch-cpu"
  url = "https://download.pytorch.org/whl/cpu"
  explicit = true

  [tool.uv.sources]
  torch = { index = "pytorch-cpu" }
  ```

  `torch>=2.0` must be a **direct member of the group**: `[tool.uv.sources]`
  does not apply to transitive dependencies. The first version listed only
  `sentence-transformers`, so `torch` resolved from PyPI as `2.16.0+cu132` with
  39 `nvidia-*`/`cuda-*` packages — a 10.2 GB image and a ~479 s build. With
  `torch` in the group, the lock resolves `torch 2.16.0+cpu` from the CPU index
  (0 nvidia packages, 151 locked packages instead of 169). **Test
  `test_rerank_group_pins_cpu_only_torch`** pins the group membership, the
  source mapping and the lock registry.

- `Dockerfile`: both `uv sync --frozen` layers add `--group rerank` (the second
  sync would otherwise remove the group packages).
- `docker-compose.yml`: `api` gets `HF_HOME: /root/.cache/huggingface` and the
  `hf_cache:/root/.cache/huggingface` volume; top-level `volumes: hf_cache:`.
- `rerank.py`: `_sigmoid(value)` (numerically stable for both signs);
  `rerank_score=_sigmoid(float(score))`; the sort key unchanged.

## Contract

```text
uv sync                      -> no torch, no sentence-transformers (unchanged default)
uv sync --group rerank       -> sentence-transformers + CPU torch installed
build_reranker(settings)     -> CrossEncoderReranker when the import succeeds,
                                NoopReranker + reranker_unavailable warning otherwise
reranker.rerank(q, chunks, k) -> rerank_score in (0, 1), descending, top_k
                                                                 (was: raw logit)
```

No API schema or route change.

## Tests

- Unit (`tests/unit/test_rerank.py`): expected scores updated to the sigmoid
  values (0.9 → 0.71095, 0.5 → 0.62246); new
  `test_sigmoid_maps_raw_logits_into_the_unit_rubric_range` (0 → 0.5, ±20 → 1/0,
  monotonic, antisymmetric); existing lazy-import and availability tests stay.
- Container (`tests/test_docker_setup.py`): compose `hf_cache` volume and
  `HF_HOME` on `api`; `docker compose config --quiet` passes.
- CI test jobs run `uv sync --frozen` (not `--all-groups`); only the `ui-smoke`
  job adds `--group ui`. The hermetic suite and the `@ui` smoke never import
  `sentence_transformers`/`torch` (the reranker tests use a fake module), so CI
  does not install the rerank group and the `image` job builds with
  `--group rerank` from the CPU index.

## Verification

Evidence (2027-01-01, Windows, Python 3.14.3):

- `uv lock` → `sentence-transformers 6.3.0`, `torch 2.16.0+cpu`
  (`source = registry https://download.pytorch.org/whl/cpu`), `transformers 5.27.1`;
  151 locked packages, 0 `nvidia-*`/`cuda-*` entries.
- `uv run ruff check --no-cache .` → All checks passed!
- `uv run pytest -q tests/unit/test_rerank.py tests/test_docker_setup.py tests/test_ci_workflow.py` → 50 passed.
- `docker compose config --quiet` → exit 0.
- `uv sync --group rerank` (host venv, Python 3.14) → `sentence-transformers==6.3.0`,
  `torch==2.16.0` (CPU index), `transformers==5.27.1`; `uv run python -c
  "importlib.util.find_spec('sentence_transformers')"` → True.
- Real model smoke (2027-01-01, host venv): `build_reranker(Settings())
  → CrossEncoderReranker cross-encoder:cross-encoder/mmarco-mMiniLMv2-L12-H384-v1`
  (load 45 s incl. weights download, `rerank_s=6.52` incl. first predict); for
  `agua mineral sin gas embotellada`: Capítulo 22 Agua **0.4913** > Capítulo 27
  Gas **0.0656** > Leche en polvo 0.0142 — graded 0..1 scores, water heading
  and gas heading separated.
- `uv run pytest -q` → 856 passed, 9 skipped; `-m smoke` 8 passed; docs links 33 passed.
- Docker rebuild after the CPU-torch fix (2027-01-01, Windows host, cached uv
  layer from the previous CUDA build): `docker build -t customs-rag:local .`
  → **140.7 s**, image **2.43 GB** (was 10.2 GB / 479.1 s with the CUDA torch);
  `docker run --rm --entrypoint python customs-rag:local -c "import torch ..."`
  → `torch 2.16.0+cpu cuda None`, `sentence_transformers 6.3.0`.
- CI: lint/regression/smoke jobs `uv sync --frozen` (no rerank group, no torch);
  `ui-smoke` `uv sync --frozen --group ui`; `tests/test_ci_workflow.py` → 9 passed.

Not verified in this turn: a full `docker compose up --build -d` with the new
image (the image now carries CPU torch and downloads ~470 MB of weights on the
first rerank; build time grows); the golden-set gate with the reranker active.

## Follow-ups

- Rebuild the stack (`docker compose up --build -d`) and re-run the water
  consult: `rerank_score` is now an independent signal and the candidates are
  reordered by the cross-encoder.
- Re-run `evals/run.py` / the golden threshold gate with `RERANK_ENABLED=true`
  and the package installed: the 0.30 rerank weight is no longer a copy of the
  similarity term, so `evals/thresholds.json` may need recalibration (a new
  spec).
- Consider a smaller `CrossEncoder` batch size setting if memory is tight in
  the image.
