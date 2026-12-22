# Backend — FastAPI

Business logic for authentication, records, validation, the verification workflow and
RPA dispatch. Field extraction itself belongs to `../ai-engine/`.

## Implemented so far

**Phase 1** — application skeleton, configuration, `GET /health`, test harness.

**Phase 2** — MongoDB Atlas connection and schema (D31):

- `app/core/db.py` — async client for FastAPI, sync client for Celery.
- `app/core/schema.py` — the eleven §6 collections and their indexes.
- `app/models/` — document shapes; `CustomerFields` is exactly the 45 M CB fields
  (D10, extended by D48).
- `GET /health/db` — readiness probe; returns 503 and an error *type*, never the URI.

Authentication is Phase 3. Field-level encryption of customer data ships in Phase 3,
before any real customer record is stored (D32).

**Phase 3** — authentication and authorization (D33, D34):

- `app/core/security.py` — Argon2id hashing, JWT issue/verify, password policy.
- `app/core/permissions.py` — `get_current_user`, `require_admin`, `owner_scope`.
- `app/core/crypto.py` — AES-256-GCM helpers for `nrc_number`, `phone_number`, `address`.
- `app/services/users.py`, `app/services/audit.py` — repositories.
- `app/api/auth.py` — the routes below.

| Method | Path | Who | Purpose |
|--------|------|-----|---------|
| `POST` | `/api/auth/login` | anyone | email + password → access token |
| `POST` | `/api/auth/logout` | authenticated | bumps `token_version`, revoking older tokens |
| `GET` | `/api/auth/me` | authenticated | the caller's profile |

Login failures return the same 401 for an unknown email and a wrong password, and are
throttled at 5 attempts per 15 minutes per email+IP (429). Every attempt is audited.
There is no public registration: accounts are created by an admin or with
`../scripts/create-admin.py`.

**Phase 4** — dashboard and account management, backend (D35–D37):

| Method | Path | Who | Purpose |
|--------|------|-----|---------|
| `GET` | `/api/dashboard/summary` | authenticated | role-aware counts and branch tallies |
| `GET` | `/api/customers` | authenticated | list, filtered and paged; other users' rows are masked |
| `GET` | `/api/customers/{id}` | owner or admin | one record with its real values |
| `DELETE` | `/api/customers/{id}` | owner or admin | soft delete |
| `GET` | `/api/users` | admin | account list, filtered and paged |
| `POST` | `/api/users` | admin | create an account |
| `PATCH` | `/api/users/{id}` | admin | name, role, branch, active flag |
| `POST` | `/api/users/{id}/password` | admin | reset a password, revoking the account's sessions |
| `DELETE` | `/api/users/{id}` | admin | close an account (soft delete) |
| `GET` | `/api/audit` | admin | append-only trail, read view only |
| `POST` | `/api/auth/password` | authenticated | change your own password, returns a fresh token |

An administrator cannot demote, deactivate or delete their own account, and the last
administrator cannot be removed (D36). A General User must always have a branch, and a
listing never returns rows another user created (D11, D35).

**Phase 5** — form uploads and stored images (D38):

| Method | Path | Who | Purpose |
|--------|------|-----|---------|
| `POST` | `/api/forms?filename=...` | authenticated with a branch | raw image body → stored scan and a `draft` row |
| `GET` | `/api/forms` | authenticated | list, filtered and paged; a General User sees only their uploads |
| `GET` | `/api/forms/{form_id}` | owner or admin | one upload's metadata |
| `GET` | `/api/forms/{form_id}/file` | owner or admin | streams the original image |
| `DELETE` | `/api/forms/{form_id}` | owner or admin | soft delete; the stored blob is kept |

Uploads accept PNG, JPEG, TIFF and WebP only — identified by magic bytes, not the
filename or browser type — and are capped at 25 MB. The request body *is* the image,
with the display name in `?filename=`, so `python-multipart` is not needed. The branch
comes from the uploader's profile (D13). Uploading the same bytes twice returns the
first row with `duplicate: true` and HTTP 200 instead of storing a second copy.
`app/core/storage.py` writes to `OPENFLOW_STORAGE_LOCAL_DIR` by default
(`backend/var/forms/`, git-ignored), or to MinIO/S3 when `OPENFLOW_STORAGE_BACKEND=s3`
and the optional `storage` extra (`boto3`) is installed.

**Phase 7** — extraction orchestration, validation and drafts (D40):

| Method | Path | Who | Purpose |
|--------|------|-----|---------|
| `POST` | `/api/forms/{form_id}/extract` | owner or admin | run §5 steps 3–7 and append one draft attempt (201) |
| `GET` | `/api/forms/{form_id}/extraction` | owner or admin | latest extraction draft for the form |

The endpoints run synchronously because the §7 stack has no Celery/Redis worker. The
service reads the stored scan, calls the local engine in `../ai-engine/` (override with
`OPENFLOW_AI_ENGINE_DIR`), records the `preprocess`, `extract` and `validate` stages in
`processing_status`, validates the 45 M CB fields (D48) and cross-field rules, and stores
the draft in `extracted_data` (unique per form and attempt; re-runs append). The source
uploader's branch is always assembled into the draft (D13). Drafts never approve a
customer or trigger RPA — human verification is Phase 8. PII/string draft fields and NRC
digit groups are encrypted at rest with the field-bound cipher; engine evidence is never
stored or audited, and the `extract` audit entry carries only non-PII detail. Error
mapping: decode/input 422, engine unavailable 503, contract/persistence failure 500,
unknown or out-of-scope form 404.
D46 adds validation trust rules: `page_frame_not_detected`,
`page_orientation_suspect` and `page_orientation_unverified` become form-level errors,
`digit_low_confidence:<field>` maps to a `low_confidence_read` warning, and any present
machine field (or NRC digit groups) with confidence below 0.75 also gets
`low_confidence_read`; the UI highlights those fields for the operator. D49 keeps the
same backend contract: `image.page.method = "feature_homography"` is accepted as page
metadata, and because feature-aligned fields are capped below 0.75 they all receive the
`low_confidence_read` warning for mandatory human verification.

**Phase 8** — human verification and approval (D41):

| Method | Path | Who | Purpose |
|--------|------|-----|---------|
| `POST` | `/api/forms/{form_id}/verification` | uploader only | approve (required fields present, optional fields allowed blank) or reject; returns the updated form, log and created customer |

Only the uploader can verify their own upload; an administrator sees the form but gets
403, and another General User gets 404 (D12). Approval validates the 45-field M CB
`CustomerFields` shape (D48), compares them field by field with the latest extraction
attempt, encrypts and inserts the `customers` record (D32/D34), moves the form to
`approved`, records the changes in `verification_logs` and marks `verify`/`save` done.
Rejection moves the form to `rejected` and creates no customer. PII change values in the
log are encrypted too. A form can be settled only once (`uq_form_id` on live customers);
repeats return 409, and extraction returns 409 after verification. Success is audited as
`approve`/`reject` with non-PII detail; in-route failures write a failed `verify`. RPA is
not triggered — that is Phase 9. After pulling Phase 8, run `init-db.py` once to create
the new `uq_form_id` index.

**Phase 9** — RPA banking-software integration (D42):

| Method | Path | Who | Purpose |
|--------|------|-----|---------|
| `GET` | `/api/rpa/logs` | authenticated | RPA attempts, owner-scoped for users and full for admins |
| `GET` | `/api/rpa/summary` | authenticated | status counts, owner-scoped for users |
| `POST` | `/api/rpa/sync` | admin | queue live approved records without a log and due retries; never calls the portal |

Only live `approved` customer records are ever queued or processed; drafts, rejected and
soft-deleted records are skipped, and Phase 8 approval never triggers RPA. The separate
Playwright worker (`../rpa/worker.py`) claims queued attempts atomically, re-checks
approval immediately before the portal call, writes every outcome to `rpa_logs` and
updates the customer's `rpa` stage and audit trail. Retries are configured with
`OPENFLOW_RPA_MAX_ATTEMPTS` (default 3) and `OPENFLOW_RPA_RETRY_BACKOFF_SECONDS` (default
300); attempt `n` waits `backoff * 2**(n-1)` and appends a new log row. Portal selectors
live in git-ignored `rpa/selectors.json` (see `../rpa/selectors.example.json`) and
credentials come only from the worker environment (`OPENFLOW_RPA_USERNAME` /
`OPENFLOW_RPA_PASSWORD`). Stored failure messages contain only the exception class name.

**Phase 10** — reporting, security hardening and deployment (D43, D44):

| Method | Path | Who | Purpose |
|--------|------|-----|---------|
| `GET` | `/api/reports/{kind}` | admin | one of the five reports (`daily_processing`, `monthly_processing`, `user_activity`, `extraction_accuracy`, `rpa_success`) |
| `GET` | `/api/reports/{kind}/export?format=xlsx\|pdf` | admin | Excel/PDF export; audited as `export` |

Reports are built from PII-minimised projections in `app/services/reports.py` with periods
selected in `Asia/Yangon` (ranges capped at 366 days); invalid parameters return 422.
Exports are dependency-free (`app/services/report_export.py`) and sent as attachments
with `Cache-Control: no-store`. The failed-login throttle (`app/core/throttle.py`) uses a
hashed Redis sorted set shared across workers when `OPENFLOW_REDIS_URL` is set and the
optional `redis` extra is installed, with the in-process store kept as a fail-safe.
`app/core/security_headers.py` adds CSP/HSTS/security headers to every response.
Production deployment uses Docker Compose (`../infra/docker-compose.prod.yml`), Nginx
(`../infra/nginx/openflow.conf`), and the images built from `Dockerfile`; see
`../docs/runbooks/deployment.md`, `security.md` and `rpa.md`.

## Configuration

Copy `.env.example` to `.env`. Two layouts are supported:

```ini
# A — the whole string from Atlas (password inside)
OPENFLOW_MONGODB_URI=mongodb+srv://user:pass@cluster/?retryWrites=true&w=majority

# B — host only, credentials separate (no percent-encoding needed)
OPENFLOW_MONGODB_URI=mongodb+srv://cluster/?retryWrites=true&w=majority
OPENFLOW_MONGODB_USER=...
OPENFLOW_MONGODB_PASSWORD='...'
```

`.env` is git-ignored. Never commit it, and never paste its contents into an issue.

Two secrets are generated for you by `../scripts/new-secret.py`:

| Variable | Purpose |
|----------|---------|
| `OPENFLOW_JWT_SECRET` | signs access tokens |
| `OPENFLOW_FIELD_ENCRYPTION_KEY` | base64 32-byte AES key for customer PII (D32) |

The encryption key decrypts stored customer data; rotating it makes existing ciphertext
unreadable, so it is set once and backed up with the database.

Form storage (Phase 5, D38):

| Variable | Purpose |
|----------|---------|
| `OPENFLOW_STORAGE_BACKEND` | `local` (default) or `s3` |
| `OPENFLOW_STORAGE_LOCAL_DIR` | root folder for `local`, default `var/forms` |
| `OPENFLOW_STORAGE_BUCKET` | bucket name for `s3` |
| `OPENFLOW_STORAGE_S3_ENDPOINT` | MinIO/S3 endpoint; empty means AWS S3 |
| `OPENFLOW_STORAGE_S3_REGION` | signing region for `s3` |
| `OPENFLOW_STORAGE_S3_ACCESS_KEY` / `OPENFLOW_STORAGE_S3_SECRET_KEY` | S3 credentials, `.env` only |

Install the S3 client only when using `s3`: `..\.venv\Scripts\python.exe -m pip install -e ".[storage]"`.

Extraction engine (Phase 7, D40):

| Variable | Purpose |
|----------|---------|
| `OPENFLOW_AI_ENGINE_DIR` | path to the local `ai-engine` directory; empty uses `../ai-engine` relative to the repository |

Reporting, RPA and deployment (Phases 9–10, D42–D44):

| Variable | Purpose |
|----------|---------|
| `OPENFLOW_REDIS_URL` | Redis URL for the shared login throttle; empty uses the in-process store |
| `OPENFLOW_REDIS_TIMEOUT_SECONDS` | Redis operation timeout (default 0.5 s; failures fall back) |
| `OPENFLOW_LOGIN_MAX_FAILURES` / `OPENFLOW_LOGIN_WINDOW_SECONDS` | Throttle limit (default 5 per 900 s) |
| `OPENFLOW_RPA_MAX_ATTEMPTS` / `OPENFLOW_RPA_RETRY_BACKOFF_SECONDS` | RPA retry policy (default 3 attempts, 300 s backoff) |

Install the Redis client only when using a shared throttle:
`..\.venv\Scripts\python.exe -m pip install -e ".[redis]"`.
Production env template: `.env.production.example`; the production stack also needs
`../infra/.env` for MinIO credentials and bucket name.

## Commands

```powershell
# run
..\.venv\Scripts\uvicorn.exe app.main:app --reload

# tests (no network; the database is stubbed) with coverage gate
..\.venv\Scripts\python.exe -m pytest -q --cov=app --cov-report=term-missing --cov-fail-under=80

# full API journey end to end against in-memory fakes (no Atlas or Docker)
..\.venv\Scripts\python.exe -m pytest tests\test_e2e_api.py

# lint
..\.venv\Scripts\ruff.exe check .

# create collections and indexes in Atlas (idempotent)
..\.venv\Scripts\python.exe ..\scripts\init-db.py

# check the connection only
..\.venv\Scripts\python.exe ..\scripts\check-db.py

# generate the two secrets, if `.env` does not have them yet
..\.venv\Scripts\python.exe ..\scripts\new-secret.py

# create the first administrator (password is asked for, not echoed)
..\.venv\Scripts\python.exe ..\scripts\create-admin.py --email admin@example.com --name "Admin" --branch Yangon
```

## Layout

```
app/api/       routes and request/response schemas
app/core/      configuration, database clients, schema, security, permissions
app/models/    MongoDB document models
app/services/  business logic
app/workers/   Celery tasks
tests/         unit and integration tests
```

## Schema rules (D31)

- `_id` is internal; business objects also have a string `customer_id` or `form_id`.
- Every document has `created_at`, `updated_at` and `deleted_at`. Deletion sets
  `deleted_at`; documents are never removed (§4.3).
- Money is a whole-kyat integer. `branch` and `account_type` are enums.
- Listing indexes lead with the dashboard's filter field and end with `created_at`.
- `users.role` is the admin bit (D22); `roles` is reserved for future permission bundles.

## Optional Gemini vision assist (D52)

`app/services/gemini_engine.py` is enabled only with `OPENFLOW_GEMINI_ENABLED=true`
plus `OPENFLOW_GEMINI_API_KEY` and `OPENFLOW_GEMINI_MODEL` from the environment/secret
store. It preprocesses the scan locally and sends **only per-field crops** of the
canonical template page to Gemini, then assembles the same 45-key contract with
mandatory handwriting warnings. The local engine is the fallback
(`OPENFLOW_GEMINI_FALLBACK_LOCAL=true`) and remains the only engine when disabled.
Real accuracy is unmeasured; tests mock the client and never call the API.

`app/services/roboflow_engine.py` adds the bank-authorised Roboflow-hosted EasyOCR
workflow (D53) as an alternative, selected with `OPENFLOW_ROBOFLOW_ENABLED=true`
(enable only one assist at a time). It reuses the same crop-only path, cannot read
checkbox marks, and is likewise covered by mocked tests only.
