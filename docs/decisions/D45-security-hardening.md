# D45 — Security audit hardening (production readiness)

**Date:** 2026-12-17
**Status:** Accepted
**Refines:** D32, D33, D34, D36, D40, D42, D43, D44

## Context

A pre-production security review of the Phase 1–10 system found no critical issues and
three high-risk gaps plus several medium/low findings: inline scripts/styles were
allowed by the CSP and tokens lived in `localStorage`; production startup accepted
placeholder/missing secrets and exposed docs; the login throttle had a check-then-record
race and unbounded in-memory keys; `full_name` and `date_of_birth` (and verification
notes) were stored in plaintext; reports and extraction had no work bounds; infrastructure
defaults left Redis unauthenticated and MinIO unencrypted, and trusted `X-Forwarded-*`
from any peer. This record documents the fixes and the few deliberate behaviours that
must not be "fixed" back.

## Decision

### Frontend and browser
- The bearer token is kept in `sessionStorage` (cleared when the tab closes, not shared
  across tabs) instead of `localStorage`.
- No inline styles or scripts ship in the build. The CSP is
  `style-src 'self'; script-src 'self'; font-src 'self'; connect-src 'self'` with
  `object-src 'none'`, `frame-ancestors 'none'` and `base-uri 'self'`; remote fonts and
  inline `style=` attributes were removed. This supersedes the inline-style allowance in
  D44.
- Every `/api` response without its own `Cache-Control` gets `Cache-Control: no-store`;
  scan downloads also set it explicitly. Route-specific headers and attachment settings
  are preserved.

### Backend configuration and surface
- `Settings.validate_production()` runs at startup and fails fast with all problems
  listed by variable name only (never values): JWT secret ≥32 chars and not a placeholder,
  MongoDB URI shape and credentials, base64 32-byte AES key, Redis URL, and S3
  credentials when storage is `s3`.
- Interactive docs (`/docs`, `/redoc`, `/openapi.json`) are disabled when
  `OPENFLOW_ENVIRONMENT=production`. `/health/db` returns only `{"status":"ok"}` or
  `{"status":"unavailable"}` (503) without exception text; extraction API errors are
  generic (`422` unreadable image, `503` engine unavailable, `500` extraction failed)
  while audit details keep the exception class name.
- Admin extraction of another user's draft remains allowed and is intentional (the
  admin can see every upload, D11). This is covered by `test_extraction_api.py`; it is
  not a scoping bug.

### Authentication and throttling
- `LoginThrottle` reserves all keys atomically *before* password verification: one
  per-email key and one per-source-IP key for login, separate user/IP keys for own
  password change. Redis executes `RESERVE_SCRIPT`/`RELEASE_SCRIPT` (Lua) over every
  key, so concurrent guesses cannot slip past the limit; the reservation is kept on
  failure and reset/released on success. Keys are SHA-256 hashed before reaching Redis
  or the local store.
- The in-process fail-safe is a bounded LRU (`OPENFLOW_LOGIN_MAX_KEYS`, default 10 000)
  with hashed keys, so spoofed emails cannot grow memory. Missing Redis, timeout or a
  Redis error still falls back to local throttling with a 30-second cooldown.
- Failed/throttled login audit entries store a 16-char SHA-256 `email_hash` instead of
  the raw address.
- `PATCH /api/users/{id}` rejects explicit `null` for `full_name`, `role` and
  `is_active` (422); `branch: null` still clears the branch. After a last-active-admin
  update/delete, the target account is restored (including clearing `deleted_at` and
  bumping `token_version`) and the request returns 409, closing the concurrent
  demote/delete race.
- Nginx adds a per-IP `limit_req` on `POST /api/auth/login` (30 r/m, burst 10, 429) in
  front of the application throttle, and sets security headers only on static responses
  through `infra/nginx/security-headers.conf` (API headers come from the backend).

### PII at rest (extends D32/D34)
- `full_name` and `date_of_birth` are now encrypted in `customers` and `extracted_data`
  in addition to `nrc_number`, `phone_number`, `address` and NRC digit groups.
- Verification log change values for `full_name`/`date_of_birth` and the free-text
  `note` are encrypted with the field/AAD binding (`verification.<field>.<direction>`,
  `verification.note`). Decryption tolerates legacy plaintext values.
- `scripts/reencrypt-pii.py` is idempotent (`--dry-run` supported), encrypts only
  plaintext string values, prints collection counts only, and is the upgrade step for
  databases created before D45.
- Audit append-only is additionally enforced by the database role: production should use
  an Atlas application user limited to `read` + `insert` (no update/delete/drop on
  `audit_logs`), with a separate migration/admin user for `init-db.py` and
  `create-admin.py`.

### Resource bounds
- Extraction endpoint runs under an `asyncio.Semaphore` (`OPENFLOW_EXTRACTION_MAX_CONCURRENCY`,
  default 2 per worker, per event loop).
- Report projections are bounded to `OPENFLOW_REPORT_MAX_ROWS` (default 50 000) plus one
  probe row; exceeding it raises `ReportRowLimitError`, mapped to a 422 asking the admin
  to narrow the range. Audit aggregation and user label reads are bounded too.

### RPA
- `rpa/bank_portal.py` requires `https://` for `login_url` and `submit_url`; plain HTTP
  is allowed only when `OPENFLOW_RPA_ALLOW_HTTP` is truthy (isolated test portal).
  URLs containing embedded credentials are rejected. Error messages remain generic.

### Infrastructure and secrets
- Production compose requires `REDIS_PASSWORD` (Redis `--requirepass`, authenticated
  healthcheck) and `MINIO_KMS_SECRET_KEY` (MinIO SSE-S3 single-key KMS; `minio-init`
  sets bucket default encryption `sse-s3`). Local compose binds Redis/MinIO to
  `127.0.0.1` only.
- Compose pins network `172.28.0.0/24`; Uvicorn uses
  `--forwarded-allow-ips 172.28.0.0/24` so proxy headers are trusted only from Nginx.
  Every service sets `no-new-privileges`. Redis is pinned to `7.4-alpine`; MinIO still
  publishes mutable tags, so pin its digest before production.
- `scripts/new-secret.py` sets `backend/.env` mode to `0600` where supported;
  `scripts/init-db.py` no longer echoes raw exception text; `.dockerignore` excludes
  env files, TLS keys and secrets.
- Residual risks documented: a brief window between a last-admin mutation and its
  convergence check is detected and reverted, and writing to Redis is best-effort during
  outage; mutable MinIO tags; local `backend/.env` existence on dev machines.

## Consequences

- Upgrade order: pull/rebuild, run `scripts/reencrypt-pii.py --dry-run` then without
  `--dry-run`, run `init-db.py` if indexes changed, configure the production audit DB
  role, confirm `infra/.env` has `REDIS_PASSWORD` and `MINIO_KMS_SECRET_KEY`, and back
  up the MinIO KMS key with the database/encryption-key backups. Existing
  `backend/.env` files with missing production secrets now fail fast at startup, which
  is intended.
- Tests: `test_config.py`, `test_throttle.py`, `test_report_repository.py`,
  `test_reencrypt_script.py`, `test_verifications.py`, `test_users_api.py`,
  `test_auth_api.py`, `test_password_api.py`, `test_security_headers.py` and updates to
  `test_extraction_api.py`, `test_health.py`, `test_forms_api.py` cover these controls.
  RPA tests cover HTTPS/embedded-credential rejection.
- Live verification against the real bank form, Atlas, deployment server and RPA portal
  still requires the external inputs tracked in the deployment runbook.
