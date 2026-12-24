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
