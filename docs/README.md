# Documentation

The authoritative specification lives at [`../ARCHITECTURE.md`](../ARCHITECTURE.md).
This folder holds supporting material only; it never overrides the specification.

| Path | Purpose |
|------|---------|
| `../ARCHITECTURE.md` | Binding decisions (D1–D47), workflow, collections, phases |
| [`QA.md`](QA.md) | Automated quality gates, local runner and CI (D47) |
| `decisions/` | One-page records for decisions that need more context than a table row |
| `diagrams/` | Architecture and data-flow diagrams |
| `runbooks/` | Operational procedures: deployment, security and RPA |

## Adding a decision

1. Record the decision in the binding table in `ARCHITECTURE.md` with the next D-number.
2. If the rationale is longer than one row, add `decisions/D<number>-<slug>.md`.
3. Update every section the decision changes in the same edit.
