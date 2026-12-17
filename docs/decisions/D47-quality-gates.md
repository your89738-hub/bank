# D47 — Quality gates, coverage and CI

**Date:** 2026-12-17
**Status:** Accepted
**Related:** D18, D20, D28, D30, D42, D45, D46

## Context

A repository-wide QA audit found that the product code was well tested per component
but the quality infrastructure had gaps:

- There was no CI workflow and no single local command that ran every gate.
- `ruff check rpa` reported 13 findings (an f-string without placeholders, a
  `try`/`except`/`continue` cleanup loop, unsorted `__all__` and imports, stale
  `noqa` comments); `ruff check scripts` reported 26 findings (mostly stale `# noqa:
  E402` and import order) in the operational scripts.
- The RPA tests covered `bank_portal.py` only (78% line coverage) and did not test the
  worker CLI argument parsing or its sanitised top-level error boundary.
- There was no coverage runner or coverage floor configured for any Python component.
- The frontend had mocked Playwright E2E coverage but no unit tests for pure helpers
  and the API wrapper (token storage, 401 handling, error parsing).
- `ARCHITECTURE.md` had the D45 and D46 rows merged onto one table line, and
  `docs/README.md` still said "D1–D45".
- `.gitignore` did not ignore coverage output files.

## Decision

Quality gates are now explicit and reproducible locally and in CI:

1. **Ruff** runs clean for `backend/` (`app tests`), `ai-engine/` (`.`), `rpa/` (`.`)
   and `scripts/` (`.`).
2. **Python tests and coverage**: pytest runs with coverage and a minimum of **80%
   line coverage** for:
   - backend: `--cov=app` (currently 93%, including repository-contract tests in
     `tests/test_repositories.py` for owner scoping, masking, encryption at rest,
     duplicate handling and conditional updates);
   - AI engine: `--cov=pipeline` (currently 90%);
   - RPA: `--cov=bank_portal` (currently 92%), with added tests for configuration
     validation, resource cleanup, missing-Playwright failure, check actions and
     `worker.py` argument parsing / error sanitisation.

   `pytest-cov>=5.0` is part of the backend `dev` extras installed by
   `scripts/setup.ps1`. Coverage settings live in each component's `pyproject.toml`;
   coverage files are git-ignored.
3. **Frontend**:
   - `npm test` runs Vitest unit tests for `format.ts` and `api.ts` (2 files, 16 tests:
     date/money/byte formatting, initials/title case, token storage, auth header,
     query filtering, file upload, 401 handling and unsubscribe, validation errors,
     network failure mapping, 204/binary responses and report export URLs);
   - `npm run build` runs `tsc --noEmit` and the Vite production build;
   - `npm run test:e2e` runs the 11 mocked Playwright UI E2E tests.

   There is no frontend coverage threshold; UI workflow coverage is enforced by the
   mocked E2E suite rather than a unit-test coverage number.
4. **Repository hygiene gate**: `scripts/qa.py` fails if `git ls-files` contains a
   tracked `.env` (except `*.example`), `selectors.json` (except
   `selectors.example.json`), key/certificate files (`.pem`, `.key`, `.p12`, `.pfx`),
   coverage output, Playwright reports/results or runtime upload/screenshot/trace
   folders.
5. **One local runner**: `python scripts/qa.py` runs every gate above (use
   `--skip-e2e` when Chromium is not installed, `--skip-frontend`/`--python-only` for
   the Python gates only). It exits non-zero if any gate fails.
6. **CI**: `.github/workflows/ci.yml` runs on pushes to `main`/`master` and on pull
   requests with two jobs: Python 3.11 (install `backend[dev]` + AI-engine
   requirements, then `python scripts/qa.py --skip-frontend`) and Node 24 in
   `frontend/` (unit tests, build, mocked E2E, Playwright artifact upload on failure).
   Workflow permissions are read-only and concurrent runs on the same ref are
   cancelled.
7. Documentation: `docs/QA.md` records the gates, commands and known limits; the
   security runbook points to the unified runner; `docs/README.md` and the root README
   reflect D1–D47.

## Consequences

- Local and CI results use the same commands, so "passes locally" and "passes CI" are
  aligned. CI validates the declared Python 3.11 floor while local development uses
  the existing 3.14.8 environment (D30) and Node 24.
- A regression below 80% line coverage in backend, AI engine or the RPA portal adapter
  fails the build. The RPA worker's `run()` scheduling loop is still exercised only
  through backend service tests and a thin CLI/error-boundary test; its coverage is
  not part of the numeric floor.
- **Still not automated here:** real-stack E2E against MongoDB Atlas, Redis, MinIO and
  the live bank portal; real scanning/accuracy validation for the bank's actual printed
  form and the D20 200-form corpus (D28 remains unset); ESLint/style linting for the
  frontend (TypeScript strict checking is the current gate); branch coverage and
  mutation testing. Synthetic tests and mocked UI E2E do not establish real-form
  extraction accuracy.
- The repository still needs network access for initial dependency installation
  (`pip`/`npm`/Playwright Chromium); checks themselves are offline after setup.
