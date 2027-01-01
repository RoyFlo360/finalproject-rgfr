# Specs

Specs are the decision record for every feature, subsystem, endpoint, schema,
pipeline stage, guardrail, CI job and evaluation item. No spec, no code.

## Lifecycle

| Status | Means |
| --- | --- |
| Draft | Being argued. No code depends on it. |
| Accepted | Approach settled; code may be written against it. |
| Implemented | Code exists, the Verification section holds real evidence, the suite is green. |
| Superseded by NNN | Replaced by a later spec; kept for the record. |

## Workflow

1. Copy `TEMPLATE.md` to the next free number: `specs/NNN-<slug>.md`.
2. Fill Problem, Goals, Non-goals, Design, Contract, Verification, Follow-ups.
3. Get it reviewed and accepted before writing code.
4. Implement; paste the commands you ran and their output in Verification.
5. Set Status to `Implemented` only when the evidence exists.
6. Add the spec to `docs/decisions.md`.

Never reuse or delete a spec number. Never edit an accepted contract silently;
a changed contract is a new spec that supersedes the old one.

## Index

| Spec | Title | Status |
| --- | --- | --- |
| [001](001-repo-skeleton.md) | Repository skeleton, config, health, container stack, CI (M1) | Implemented |
| [002](002-corpus-ingestion.md) | Corpus ingestion (M2–M5) | Implemented |
| [003](003-retrieval.md) | Retrieval (M6) | Implemented |
| [004](004-classification-api.md) | Classification API (M7–M8) | Implemented |
| [005](005-chat-reviews-observability.md) | Chat, reviews, trace, ingest/review endpoints | Implemented |
| [006](006-ui-evals.md) | JS web UI and golden-set evals | Implemented |
| [007](007-abstained-card-and-reformulation.md) | Abstained card band/code presentation, reformulation token headroom, reasoning-model fallback | Implemented |
| [008](008-output-cap-and-demo-chips-preference.md) | Generation output cap 3000; «Probar ejemplo» chips behind an interface preference (default off) | Implemented |
| [009](009-scope-gate-classifier-budget.md) | Scope-gate classifier output-token and timeout budget in settings | Implemented |
| [010](010-conversation-message-ordering.md) | Conversation message ordering: user before assistant in each exchange | Implemented |
| [011](011-ci-pipeline.md) | CI pipeline: lint gate, parallel image build, headless UI smoke, verified-image release gate | Implemented |
| [012](012-ui-static-server-no-store.md) | UI static server sends `Cache-Control: no-store` (stale `app.js` hid the «Probar ejemplo» chips) | Implemented |
| [013](013-product-name-paca.md) | Product name: PACA — Product Analysis & Classification Agent | Implemented |
| [014](014-paca-logo-svg.md) | Final PACA logo converted to SVG and wired into the UI (header emblem, home screen, favicon) | Implemented |
| [015](015-agent-trace-log-files.md) | Agent trace log files: one `<level>-<timestamp>.txt` per classification call | Implemented |
| [016](016-prompt-injection-scope-gate.md) | Prompt-injection and meta-instruction refusal in the scope gate | Implemented |
| [017](017-logfire-export.md) | Pydantic Logfire export (redacted) with trace events and FastAPI spans | Implemented |
| [018](018-classification-response-cache.md) | Redis exact + semantic classification response cache | Implemented |
| [019](019-reranker-default-on.md) | Reranker enabled by default (lazy cross-encoder, graceful no-op) | Implemented |
| [020](020-review-feedback-golden-set.md) | Review decisions feed the golden set (request context + exporter) | Implemented |
| [021](021-quality-ci-workflows.md) | Scheduled quality workflows: performance and mutation jobs | Implemented |
| [022](022-usage-ledger-and-metrics.md) | Usage ledger and metrics endpoint | Implemented |
| [023](023-bounded-agent-tools.md) | Bounded, feature-flagged classification agent with read-only tools | Implemented |
| [024](024-agent-trace-audit-and-answer-coercion.md) | Agent answer coercion, repair turn, and trace INPUT/TOOLS sections | Implemented |
| [025](025-abstained-card-chosen-candidate.md) | Abstained card shows the chosen candidate, not the retrieval rank-1 | Implemented |
| [026](026-reranker-activation.md) | Reranker activation: CPU-torch dependency group, image wiring, sigmoid calibration | Implemented |
| [027](027-reranker-startup-prefetch.md) | Reranker startup prefetch and download status in the UI | Implemented |
