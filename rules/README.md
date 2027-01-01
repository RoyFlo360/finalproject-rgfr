# Rules

Prescriptive rules for changing this repository. Rules say what a change
**must** do; [`docs/`](../docs/README.md) describes what the system **is**; the
approved [`plan.md`](../plan.md) fixes scope.

## Index

| File | State | Read it when you are |
| --- | --- | --- |
| [testing.md](testing.md) | active | writing tests, adding a suite, choosing a technique, judging a mutation run |
| [documentation.md](documentation.md) | active | writing a spec, updating docs or rules, closing out a change |
| [development.md](development.md) | active | placing code, adding a route, a port, a fake or a dependency factory |
| [api.md](api.md) | active | adding or changing an endpoint, status code or error body |
| [pipeline.md](pipeline.md) | active | touching stage order, cleaning separation or ingestion failure semantics |
| [data.md](data.md) | active | loading a DuckDB/CSV/PDF snapshot, handling provenance, schema and indexes |
| [chunking.md](chunking.md) | active | touching the chunk contract, the text format or a strategy |
| [retrieval.md](retrieval.md) | active | touching hybrid retrieval, fusion, reranking or the rate filter path |
| [security.md](security.md) | active | handling secrets, input caps, uploads, the scope gate, guardrails |
| [qa.md](qa.md) | active | deciding whether a change is done and what evidence to paste |
| [closeout.md](closeout.md) | active | finishing a change: which files must be updated |

All rule files are active and in force for every change; the subsystems they
govern (corpus, retrieval, classification, chat, UI, evals) are implemented.

## Precedence

1. Code and tests.
2. Implemented spec (`specs/`).
3. `plan.md` (approved scope).
4. `AGENTS.md`.
5. These rules.
6. Descriptive docs in `docs/`.

A conflict is a defect in the lower source; fix it in the same change.

## Where content lives

| Content | Location |
| --- | --- |
| Quickstart, how to run | `README.md` |
| Approved scope and architecture | `plan.md` |
| Why a decision was made, with verification | `specs/NNN-*.md` |
| What the system **is** | `docs/` |
| What a change **must** do | `rules/` |
| Agent/operator orientation | `AGENTS.md` |

## Status

The project is at M11: milestones M1–M11 are implemented (specs 001–025) —
corpus ingestion, retrieval, classification API, chat/reviews/trace,
observability trace sink, the JS UI and evals, plus prompt-injection refusal,
Logfire export, the Redis response cache, reranker default-on, review feedback
into the golden set, the scheduled quality workflows (performance + mutation),
the usage ledger/metrics and the optional bounded classification agent with
read-only tools (`AGENT_ENABLED`, off by default). Every rule
file is active; the CLAUDE.md and mockup files are not rule sources. The
docs link test (`tests/test_docs_links.py`) enforces that this index and the
docs index link every file in their folder.
