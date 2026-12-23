# Rules

Prescriptive rules for changing this repository. Rules say what a change
**must** do; [`docs/`](../docs/README.md) describes what the system **is**; the
approved [`plan.md`](../plan.md) fixes scope.

## Index

| File | State | Read it when you are |
| --- | --- | --- |
| [testing.md](testing.md) | **active** | writing tests, adding a suite, choosing a technique, judging a mutation run |
| [documentation.md](documentation.md) | **active** | writing a spec, updating docs or rules, closing out a change |
| [development.md](development.md) | planned | placing code, adding a route or a dependency factory |
| [pipeline.md](pipeline.md) | planned | touching stage order or the cleaning separation |
| [data.md](data.md) | planned | loading a DuckDB/CSV/PDF snapshot, handling provenance |
| [chunking.md](chunking.md) | planned | touching the chunk contract or a strategy |
| [retrieval.md](retrieval.md) | planned | touching hybrid retrieval, fusion, reranking, confidence |
| [api.md](api.md) | planned | adding or changing an endpoint, status code or error body |
| [qa.md](qa.md) | planned | deciding whether a change is done and what evidence to paste |
| [security.md](security.md) | planned | handling secrets, input caps, guardrails, uploads |
| [closeout.md](closeout.md) | planned | finishing a change: which files must be updated |

## Precedence

1. Code and tests.
2. `plan.md` (approved scope).
3. These rules.
4. Descriptive docs in `docs/`.

A conflict is a defect in the lower source; fix it in the same change.

## Status

The project is in planning. `testing.md` and `documentation.md` are active
because they govern how the plan itself is written down and how the first code
will be tested. The remaining rule files are drafted with the subsystem they
govern.
