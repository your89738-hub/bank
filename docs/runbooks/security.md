# Security review and testing runbook

Phase 10 (D44, hardened by D45). This is the checklist used before each deployment and
after any change that touches authentication, customer data, exports, RPA or
infrastructure.

## Automated checks

The unified runner (D47) executes every automated gate below, including the tracked
secret/artifact check, Ruff for all Python components, pytest with 80% coverage
floors, frontend unit tests/build and mocked Playwright E2E:

```powershell
# from the repo root
.\.venv\Scripts\python.exe scripts\qa.py
# Python-only (the CI python job): --skip-frontend; no Chromium: --skip-e2e
```

Individual commands, limits and CI details are in [`../QA.md`](../QA.md). Component
commands (PowerShell shown):

```powershell
cd backend
..\.venv\Scripts\python.exe -m pytest -q --cov=app --cov-fail-under=80
..\.venv\Scripts\ruff.exe check app tests

cd ..\rpa
..\.venv\Scripts\python.exe -m pytest -q tests --cov=bank_portal --cov-fail-under=80
..\.venv\Scripts\ruff.exe check .

cd ..\ai-engine
..\.venv\Scripts\python.exe -m pytest -q --cov=pipeline --cov-fail-under=80
..\.venv\Scripts\ruff.exe check .

cd ..\scripts
..\.venv\Scripts\ruff.exe check .

cd ..\frontend
npm test
npm run build
npm run test:e2e
```

`backend/tests/test_security.py`, `test_security_headers.py`, `test_throttle.py`,
`test_config.py`, `test_report_repository.py`, `test_reencrypt_script.py` and the API
tests cover password hashing, JWT tampering/expiry, role and owner scoping, atomic
per-email+per-IP login throttling (local + Redis fail-safe, bounded local keys, hashed
keys), password-change throttling, production config validation, security headers/no-store,
PII masking/encryption (including `full_name`, `date_of_birth` and verification notes),
legacy re-encryption, audit append-only access, bounded reports, last-admin race
handling, admin-only reports/exports and export auditing. RPA tests cover HTTPS and
embedded-credential rejection, selector/credential validation, redaction and the
worker CLI error boundary. Frontend unit tests cover formatting and the API wrapper;
mocked Playwright E2E covers the main UI flows. The frontend has no inline `style=`
attributes and no `localStorage` token storage; the strict CSP must stay intact.

## Controls in place

| Area | Control |
|------|---------|
| Passwords | Argon2id, minimum 12 characters with letters and digits; rehash on login when parameters change |
| Tokens | HS256 JWT with `sub`, `role`, `ver`, `iat`, `exp`, `jti`; stored in `sessionStorage`; logout/password change/admin changes bump `token_version` |
| Authorization | Backend dependencies `CurrentUser` / `AdminUser`; listings filtered in the query by `owner_scope` (D11); reports and exports are admin-only; admin access to any user's upload/extraction is intentional (D11/D45) |
| Login throttle | 5 failures / 15 minutes per email and per source IP, reserved atomically before password verification; Redis Lua shared counter with SHA-256 hashed keys and in-process bounded LRU fail-safe (30 s cooldown); Nginx `limit_req` 30 r/m on `/api/auth/login` |
| Password change | Separate user/IP throttle keys; failed current-password attempts count toward the limit |
| Production config | Startup fails fast when JWT secret, encryption key, Atlas URI/credentials, Redis URL or S3 credentials are missing/placeholder; error lists variable names only |
| API surface | `/docs`, `/redoc`, `/openapi.json` disabled in production; `/health/db` returns status only; extraction errors are generic; unexpected details stay in audit as exception class names |
| PII at rest | `full_name`, `nrc_number`, `date_of_birth`, `phone_number`, `address`, NRC digits and verification notes/corrected values encrypted with AES-256-GCM, field name bound as AAD (D32/D34/D45); legacy rows encrypted by `scripts/reencrypt-pii.py`; MinIO SSE-S3 enabled in the production stack |
| PII in responses | Masking applied server-side after decryption for non-owner rows; reports use PII-minimised projections; logs/audit carry no customer values or secrets; failed-login audit stores only a 16-char email hash |
| Audit trail | Append-only `audit_logs` enforced in code and recommended via an Atlas `read`+`insert` application role; every sign-in, upload, extraction, verification, RPA queue sync, account change, delete and report export is recorded |
| Soft delete | `deleted_at` timestamps; rows and stored blobs stay for the trail; queries filter `deleted_at: null` |
| Account guards | Self-demotion/deactivation/deletion blocked; last active admin protected, with concurrent-race restore and 409; explicit `null` for required-ish fields rejected |
| RPA | Approved live records only; re-checked at claim time; credentials only in worker env/secret store; portal URLs require HTTPS unless `OPENFLOW_RPA_ALLOW_HTTP` is explicitly set for an isolated test portal; embedded URL credentials rejected; failure messages are exception class names only |
| Report exports | XLSX/PDF built from bounded projections; `Content-Disposition: attachment`; `Cache-Control: no-store`; audited as `export`; PDF escapes special characters and limits cell length |
| Resource bounds | Extraction concurrency cap per worker (`OPENFLOW_EXTRACTION_MAX_CONCURRENCY`); report row cap (`OPENFLOW_REPORT_MAX_ROWS`) mapped to 422 |
| Transport | TLS at Nginx (TLS 1.2/1.3), HTTP→HTTPS redirect; static responses get security headers from `infra/nginx/security-headers.conf`, API responses from the backend middleware; strict CSP (`style-src 'self'`, no `'unsafe-inline'`); HSTS in production; `/api` responses default to `Cache-Control: no-store`; scan downloads always `no-store` |
| Infrastructure | Compose pins subnet `172.28.0.0/24` and Uvicorn trusts proxy headers only from it; Redis requires a password; MinIO uses SSE-S3; services run with `no-new-privileges`; local compose binds Redis/MinIO to loopback; MinIO tags should be pinned by digest before production |
| Secrets | Only `.env` / deployment secret store; `.gitignore` excludes `.env`, selector profiles, certs and runtime data; `new-secret.py` restricts `.env` permissions; `.dockerignore` excludes env/TLS/secret files |

## Manual checks before go-live

1. Confirm no secrets are tracked: `git ls-files` must not include `.env`, `*.pem`,
   `*.key`, `rpa/selectors.json` or browser traces. Rotate anything ever committed.
2. Run `scripts/reencrypt-pii.py --dry-run` against the target database, then run it
   without `--dry-run`; confirm the second run reports `changed=0` on all collections.
3. Confirm the production Atlas application user has no update/delete/drop rights on
   `audit_logs` (use a separate admin/migration user for `init-db.py` and
   `create-admin.py`), and that startup fails fast when a required secret is blanked in
   a test copy of the environment.
4. Sign in as a General User and confirm:
   - only their own forms/customers/RPA logs are visible;
   - `/api/users`, `/api/audit`, `/api/reports/*` and `/api/rpa/sync` return 403;
   - another user's customer id returns 404.
5. Confirm an administrator can list all accounts, close/deactivate a user, and that
   the closed user's token stops working immediately.
6. Confirm login throttling across workers (Redis) and with Redis stopped (fail-safe),
   that the 6th failed attempt is 429, and that throttled audit entries contain
   `email_hash` rather than an email address. Confirm repeated wrong current-passwords
   on `/api/auth/password` are throttled.
7. Confirm report exports open in Excel/PDF readers and appear in the audit trail as
   `export`; verify no PII appears in reports or export audit details; confirm an
   oversized date range returns 422 rather than exhausting memory.
8. Confirm RPA never queues a draft/rejected/soft-deleted record:
   `POST /api/rpa/sync` only queues live `approved` records; worker re-checks approval
   before opening the portal. Confirm a plain-HTTP or credentialed portal URL is refused
   at configuration load.
9. Check response headers in production for both static and API responses:
   `Strict-Transport-Security`, `Content-Security-Policy` (no `'unsafe-inline'`),
   `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`,
   `Referrer-Policy: no-referrer`, `Permissions-Policy`; check `/api/*` has
   `Cache-Control: no-store`, and `/docs`, `/redoc`, `/openapi.json` return 404.
10. Check Nginx: `server_tokens off`, only 80/443 public, MinIO/Redis/backend not
    published, request body limit 30 MB matches the 25 MB upload cap; Redis requires
    auth (`redis-cli ping` without the password fails); MinIO reports the bucket
    encrypted with SSE-S3; `docker compose config` accepts the pinned subnet.
11. Test backup restore in a non-production environment and verify the encryption key
    and MinIO KMS key backups work together with the database/object backups.
12. Review `docs/decisions/D44-security-deployment.md`,
    `docs/decisions/D45-security-hardening.md` and update them when controls change.

## Incident response quick steps

1. **Suspected credential leak** — rotate Atlas credentials, JWT secret (invalidates all
   sessions), Redis password, MinIO access keys/KMS key, and RPA portal credentials;
   update `.env`/secret store and restart the stack.
2. **Suspected encryption-key leak** — rotate the encryption key by decrypting and
   re-encrypting customer records with a controlled script before deleting the old key;
   preserve audit logs. Treat the MinIO KMS key the same way for stored scans.
3. **Compromised account** — deactivate/close it as administrator (bumps
   `token_version`), review `audit_logs` filtered by actor, and check RPA logs.
4. **Abuse / password guessing** — confirm 429 responses and audit `throttled` entries;
   block the source at the firewall/Nginx if needed.
5. **Database or object-store outage** — `/health/db` returns 503; use the deployment
   rollback procedure and Atlas/MinIO backups. Never bypass audit logging.
6. Preserve evidence: export `audit_logs` (admin only) and copy container logs before
   restarting.
