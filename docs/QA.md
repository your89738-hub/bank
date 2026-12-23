# Quality assurance

This document records the automated QA gates, how to run them and what they do not
cover. The binding decision is D47 in [`../ARCHITECTURE.md`](../ARCHITECTURE.md); the
security checklist and manual go-live checks remain in
[`runbooks/security.md`](runbooks/security.md).

## One command

From the repository root, after `scripts/setup.ps1` (or equivalent pip/npm installs):

```powershell
# every gate: tracked-file hygiene, Ruff, pytest + coverage, frontend unit tests,
# production build and mocked Playwright E2E
.\.venv\Scripts\python.exe scripts\qa.py

# skip only the browser E2E (machine without Chromium)
.\.venv\Scripts\python.exe scripts\qa.py --skip-e2e

# Python gates only (used by the Python CI job)
.\.venv\Scripts\python.exe scripts\qa.py --skip-frontend
```

`--python-only` is an alias for `--skip-frontend`. The runner prints PASS/FAIL per
gate and exits non-zero if any gate fails.

## Gates

| Gate | What runs | Floor / expectation |
|------|-----------|---------------------|
| Tracked-file hygiene | `git ls-files` scan in `scripts/qa.py` | No tracked `.env` (other than `*.example`), `selectors.json` (other than `selectors.example.json`), `.pem`/`.key`/`.p12`/`.pfx`, coverage output, Playwright reports/results, or runtime upload/screenshot/trace folders |
| Python lint | `ruff check` in `backend/` (`app tests`), `ai-engine/`, `rpa/`, `scripts/` | Zero findings |
| Backend tests | `pytest -q --cov=app --cov-fail-under=80` in `backend/` | All tests pass; line coverage ≥ 80% (93% at D47; includes repository-contract tests against recording collection fakes) |
| AI-engine tests | `pytest -q --cov=pipeline --cov-fail-under=80` in `ai-engine/` | All tests pass; line coverage ≥ 80% (90% at D47) |
| RPA tests | `pytest -q tests --cov=bank_portal --cov-fail-under=80` in `rpa/` | All tests pass; `bank_portal.py` line coverage ≥ 80% (92% at D47) |
| Frontend unit tests | `npm test` in `frontend/` (Vitest, Node environment) | Formatting and API-wrapper tests pass |
| Frontend build | `npm run build` in `frontend/` | `tsc --noEmit` and Vite production build succeed |
| Frontend E2E | `npm run test:e2e` in `frontend/` (Playwright, Chromium) | All mocked-backend UI flows pass |

Coverage configuration lives in `backend/pyproject.toml` and
`ai-engine/pyproject.toml`; `.coverage*` and `htmlcov/` are git-ignored.
`pytest-cov` is installed by the backend `dev` extras (`scripts/setup.ps1`).

## Per-component commands

```powershell
# backend
cd backend
..\.venv\Scripts\ruff.exe check app tests
..\.venv\Scripts\python.exe -m pytest -q --cov=app --cov-report=term-missing --cov-fail-under=80

# ai-engine
cd ..\ai-engine
..\.venv\Scripts\ruff.exe check .
..\.venv\Scripts\python.exe -m pytest -q --cov=pipeline --cov-report=term-missing --cov-fail-under=80

# rpa (no browser or network needed for the unit tests)
cd ..\rpa
..\.venv\Scripts\ruff.exe check .
..\.venv\Scripts\python.exe -m pytest -q tests --cov=bank_portal --cov-report=term-missing --cov-fail-under=80

# scripts
cd ..\scripts
..\.venv\Scripts\ruff.exe check .

# frontend
cd ..\frontend
npm test
npm run build
npx playwright install chromium   # once per machine
npm run test:e2e
```

## Continuous integration

`.github/workflows/ci.yml` mirrors the gates above on every push to `main`/`master`
and every pull request:

- **Python job** — Ubuntu, Python 3.11 (the declared minimum in `requires-python`,
  D25; local development remains Python 3.14.8 per D30). Installs
  `backend[dev]` and `ai-engine/requirements.txt`, then runs
  `python scripts/qa.py --skip-frontend`.
- **Frontend job** — Ubuntu, Node 24, `npm ci`, `npm test`, `npm run build`,
  Playwright Chromium install and `npm run test:e2e`. On failure, `frontend/test-results`
  is uploaded as the `playwright-artifacts` artifact.

Playwright browser testing in this repo is **mocked-backend UI E2E**: the real React
app runs against an in-browser fake of `/api/**`. It needs no backend, Atlas, Redis,
MinIO or Docker.

## Known limits and manual gates

These are intentionally outside the automated gates and must not be reported as passed:

- **Real-form extraction accuracy** requires a calibrated template for the bank's
  printed form and the D20 200-form anonymised corpus; D28's threshold remains unset.
  Current engine tests use synthetic forms only (D46, D49), and no real-form accuracy is
  claimed.
- **Burmese handwriting** may receive local suggestions for 15 selected manual text fields
  (D18 amended by D51), but real handwriting accuracy is not claimed: the shipped model
  is a synthetic-Myanmar-font bootstrap, human verification remains mandatory, and real
  labelled samples/calibration are still pending.
  mandatory.
- **Real-stack E2E** against MongoDB Atlas, Redis, MinIO, Nginx/TLS and the live bank
  portal needs credentials/infrastructure unavailable in CI (Atlas DNS, Docker daemon
  and infra `.env` were unavailable during D47 verification). Live RPA portal
  selectors, URLs and sandbox credentials are still pending (D42).
- **GPU training path** (`ai-engine/training/train_ctc_recognizer.py`) is not run in CI
  (CPU-only environment): dataset preparation and metrics are unit-tested, but the
  PyTorch/ONNX training itself must be validated on Colab before any model is shipped.
- **Model upgrades** require manual/offline registry review: `python -m pipeline.model_registry verify` checks SHA-256 integrity; `retrain_digit_model.py` / `calibrate_checkbox.py` produce candidates only and do not promote them automatically.
- **Gemini/Roboflow vision assists (D52/D53)** are tested only with mocked clients: no API key or
  network is used in CI, so its live accuracy on Burmese handwriting and the M CB form
  is unmeasured. It is disabled by default; enabling it in a deployment also depends on
  the bank's authorisation and data-processing terms. A D20-corpus comparison is
  required before any accuracy claim. The Roboflow workflow response schema is also unverified until a live key is used on synthetic data.
- **Frontend lint/accessibility/coverage**: there is no ESLint or automated
  accessibility suite configured, and no frontend coverage threshold; TypeScript
  strict checking, Vitest unit tests and mocked E2E are the current frontend gates.
- **RPA worker `run()` path**: coverage floor measures `bank_portal.py`; the worker
  scheduling loop is covered indirectly through backend `RpaWorker` tests and CLI
  parsing / error-boundary tests.
- **Third-party test warnings**: pytest currently reports a Starlette/httpx
  deprecation warning and a short-HMAC-key warning from a deliberate security test.
  Neither is a test failure or a product defect.
- **Manual go-live checks** (secrets, Atlas audit role, Redis/MinIO/TLS inspection,
  backup restore) are listed in [`runbooks/security.md`](runbooks/security.md).
