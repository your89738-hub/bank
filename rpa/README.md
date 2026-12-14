# RPA — Playwright

Phase 9. The worker processes **approved records only** (§8) and never sees records
that a human has not verified.

## Guardrails

- Credentials come from environment variables or a secrets store; never from the repo.
- Every run writes an `rpa_logs` entry with its outcome.
- Failures are retried according to a policy defined in Phase 9, not silently dropped.

Phase 1 ships the folder and dependency pin only.
