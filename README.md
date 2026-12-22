# OpenFlow AI — Banking Automation

Web-based system that reads structured fields from handwritten bank account-opening
forms, lets a human verify and correct them, stores approved records in MongoDB Atlas,
and automates entry into authorised banking software.

**The authoritative specification is [`ARCHITECTURE.md`](ARCHITECTURE.md).** Every change
must match it, including the binding decisions D1–D51.

## Status

| Item | State |
|------|-------|
| Specification | v2.18 - decisions D1-D53 recorded (D50/D51 2026-12-18; D52 2026-12-21; D53 2026-12-22) |
| Implementation | Phases 1–10 done (2026-12-14 … 2026-12-17) |
| Database | MongoDB Atlas - database `openflow`, eleven collections with indexes (D31; `training_samples` added by D50) |
| Auth | Argon2id + JWT, admin/user roles, audit trail (D33) |
| Uploads | Raw-body image upload, local or S3/MinIO storage, per-owner dedupe, preview and soft delete (D38) |
| Extraction | OpenCV page alignment with illumination-normalized detection and reference-image orientation matching, local SIFT feature-homography fallback for real photos with low-confidence cap (D49), single template with required reference image (45-field M CB `v2-mcb-2026` default per D48), local digit MLP + active model registry with SHA-256, checkbox/vocabulary reading with calibrated artifact, local Burmese handwriting line suggestions for 15 selected text fields requiring human verification (D18 amended by D51, `openflow-ai-0.7.0`), D28 evaluation harness | Optional bank-authorised Gemini crop assist (off by default, D52) with local fallback. Optional bank-authorised Roboflow EasyOCR workflow (D53) is an alternative to Gemini, one at a time.
| Validation | Synchronous extraction endpoints, stage tracking, cross-field validation, encrypted drafts and scan-plus-draft Uploads preview; D46 warning mappings, gap/orientation fail-safes and low-confidence highlighting, including all feature-aligned photo fields below 0.75 (D40, D46, D49) D51 adds `handwriting_suggested` + `human_verification_required` warnings and accepts manual values only with the matching warning for selected fields. |
| Verification | Owner-only approval/rejection, encrypted customer records, field-by-field change log, stage and audit tracking, editable scan-beside-fields screen (D41) Approved consented forms trigger best-effort encrypted training capture after approval (D50); every machine suggestion remains human-verified. |
| Training pool | Explicit per-form consent (`training_consent`), encrypted `training_samples`, best-effort post-approval capture, admin review/purge/erase/export, owner withdrawal, 180-day default retention, never mixed with D20 corpus (D50) |
| RPA | Approved-record queue sync, separate Playwright worker with retry/backoff, owner-scoped logs and summary, `/rpa` page (D42) |
| Reporting | Five administrator-only reports with Excel/PDF exports recorded in the audit trail (D43) |
| Scope | Structured extraction plus local D51 Burmese handwriting suggestions for selected manual text fields (D18 amended); single form template (D27); local consent-gated training pool separate from the D17/D20 corpus (D50); accuracy gate pending the 200-form corpus (D20, D28); real handwriting accuracy unmeasured |
| Deployment | Docker Compose on Ubuntu Server with Nginx TLS gateway, internal Redis/MinIO, backend image and runbooks (D44); live host pending. Separate-frontend testing option on Vercel + Render documented in [`docs/runbooks/render-vercel.md`](docs/runbooks/render-vercel.md) (synthetic/pilot data only) |
| QA | Ruff for all Python, pytest with 80% coverage floor (backend, AI engine, RPA portal adapter), frontend Vitest unit tests, TypeScript build, mocked Playwright E2E, `scripts/qa.py` and GitHub Actions CI (D47); real-stack E2E and real-form corpus pending Model registry integrity, training-pool encryption/admin controls and D51 suggestion warnings are covered by synthetic tests. | Gemini assist is covered by mocked tests only; live accuracy unmeasured.

## Repository layout

```
docs/         decisions, diagrams and runbooks
frontend/     React + TypeScript (Vite)
backend/      FastAPI application and tests
ai-engine/    OpenCV field detection + digit/checkbox/vocabulary + local handwriting suggestions, model registry
rpa/          Playwright workers
infra/        Docker, compose and environment templates
ui-reference/ visual sample (read-only, never imported)
scripts/      developer and operations helpers
```

`ui-reference/` is quarantined: it is the visual starting point, not application code
(D2, D5). It is deleted once the React frontend exists (D24).

## Quick start

Prerequisites: Python 3.11+, Node.js 20+, Docker (optional, for Redis/MinIO).

```powershell
# 1. Python environment (backend + ai-engine)
.\scripts\setup.ps1

# 2. Backend (needs backend\.env — copy backend\.env.example)
cd backend
..\.venv\Scripts\uvicorn.exe app.main:app --reload

# 3. Frontend (second terminal)
cd frontend
npm install
npm run dev
```

The backend exposes `GET /health` and `GET /health/db`. The frontend dev server proxies
`/api`, `/health` and `/health/db` to `http://localhost:8000`.

Database setup (idempotent):

```powershell
cd backend
..\.venv\Scripts\python.exe ..\scripts\check-db.py   # connection only
..\.venv\Scripts\python.exe ..\scripts\init-db.py    # collections + indexes
```

Local Redis and MinIO:

```powershell
cd infra
copy .env.example .env
docker compose up -d
```

## Quality gates

```powershell
# all gates (Python lint/tests/coverage, frontend unit tests/build, mocked Playwright E2E)
.\.venv\Scripts\python.exe scripts\qa.py

# without browser E2E
.\.venv\Scripts\python.exe scripts\qa.py --skip-e2e
```

CI runs the same gates in `.github/workflows/ci.yml`. See [`docs/QA.md`](docs/QA.md)
for the gate list, coverage floors, CI jobs and known limits (real-stack E2E, the D20
corpus and live RPA verification are still manual/pending).

## Conventions

- No secrets in the repository. Use `.env` files, never commit them.
- `backend/` owns business logic; `ai-engine/` only extracts fields.
- Customer data follows A4.3 and A8 of the specification: masked, encrypted and
  soft-deleted, with form images protected (D50 `training_samples` is the explicit
  hard-delete exception for consent withdrawal/erasure/expiry).
  soft-deleted, with form images protected.
- Commit messages follow Conventional Commits (`feat:`, `fix:`, `docs:`, `test:`, …).

## Environment note

D25 targets Python 3.11. This machine currently ships Python 3.14.8, and no 3.11
interpreter is installed. Phase 1 created the environment with 3.14.8 and records the
deviation in `ARCHITECTURE.md` (D30); the environment is re-checked before Phase 6.
