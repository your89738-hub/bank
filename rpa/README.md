# RPA — Playwright

Phase 9 (D42). The worker processes **approved records only** (A5 step 10, A8) and never
contacts the banking portal for a draft, rejected or soft-deleted record.

## Guardrails

- Queueing is separate from approval: Phase 8 never triggers RPA. An administrator runs
  `POST /api/rpa/sync`, which queues only live `approved` records and failed attempts
  whose exponential backoff is due. It never opens the banking portal.
- The worker claims one queued attempt atomically, re-reads the customer through
  `get_approved_for_rpa`, and fails the attempt without calling the portal if the record
  is missing, deleted or not approved.
- Every attempt is an `rpa_logs` row and every outcome is written to `audit_logs` as an
  `rpa` action.
- Retry policy: `OPENFLOW_RPA_MAX_ATTEMPTS=3` (configurable on the backend) and
  `OPENFLOW_RPA_RETRY_BACKOFF_SECONDS=300`, doubled for each further attempt. Retries
  append a new attempt row; old rows are kept. Attempts stuck in `running` past the lease
  are failed by `recover_stale` and become eligible for retry.
- Failure text in `rpa_logs`/`audit_logs` contains only the exception class name — never
  a customer value, password or portal URL.
- Credentials come from the worker environment or a deployment secrets store:
  `OPENFLOW_RPA_USERNAME` and `OPENFLOW_RPA_PASSWORD`. They are never committed or put in
  `backend/.env`.

## Quality checks

From `rpa/` (no browser or live portal is needed for these tests; Playwright is
imported lazily):

```powershell
..\.venv\Scripts\ruff.exe check .
..\.venv\Scripts\python.exe -m pytest -q tests --cov=bank_portal --cov-report=term-missing --cov-fail-under=80
```

`tests/test_bank_portal.py` covers selector/credential validation, HTTPS enforcement,
redaction, field mapping and submit actions; `tests/test_worker.py` covers CLI argument
parsing and the sanitised top-level error boundary. The repository-wide runner is
`..\.venv\Scripts\python.exe ..\scripts\qa.py` (see `../docs/QA.md`).

## Configure the bank portal

1. Copy `selectors.example.json` to `selectors.json` (git-ignored) and replace the URLs,
   selectors and field actions with the real banking software values. `fields` must cover
   the seven required customer fields; `initial_deposit` is optional and only filled when
   the approved record contains one (D48). `action` is `fill`, `select` or `check`.
   Optional `date_format` is `iso` or `dmy`.
2. Install the worker dependencies in a separate virtualenv (the backend does not need
   Playwright): `pip install -r rpa/requirements.txt` and `playwright install chromium`.
3. Export credentials in the worker environment and run from `backend/` so `.env` is
   loaded:

```powershell
$env:OPENFLOW_RPA_USERNAME = "rpa-worker"
$env:OPENFLOW_RPA_PASSWORD = "<from-secret-store>"
..\.venv\Scripts\python.exe ..\rpa\worker.py --sync --recover-stale --limit 20 --selectors ..\rpa\selectors.json
```

Use `--sync-only` to queue approved records and recover stale claims without opening a
browser. The worker exits non-zero when any processed attempt failed, so the scheduler
can alert. `selectors.json`, portal screenshots and real credentials must never be
committed.

The real banking portal URL, selectors, workflow and sandbox credentials are still
required before a live run can be verified. Until they are supplied, the adapter and
worker are covered by fake-portal tests (`pytest rpa/tests`) and the backend test suite.
