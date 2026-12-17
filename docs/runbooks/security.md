# Security review and testing runbook

Phase 10 (D44). This is the checklist used before each deployment and after any change
that touches authentication, customer data, exports, RPA or infrastructure.

## Automated checks

Run from the repo root (PowerShell shown):

```powershell
cd backend
..\.venv\Scripts\python.exe -m pytest -q
..\.venv\Scripts\python.exe -m ruff check app tests

cd ..\rpa
..\.venv\Scripts\python.exe -m pytest tests -q

cd ..\ai-engine
..\.venv\Scripts\python.exe -m pytest -q
..\.venv\Scripts\python.exe -m ruff check .

cd ..\frontend
npm run build
```

`backend/tests/test_security.py`, `test_security_headers.py`, `test_throttle.py` and the
API tests cover password hashing, JWT tampering/expiry, role and owner scoping, login
throttling (local + Redis fail-safe), security headers, PII masking/encryption, audit
append-only access, admin-only reports/exports and export auditing.

## Controls in place

| Area | Control |
|------|---------|
| Passwords | Argon2id, minimum 12 characters with letters and digits; rehash on login when parameters change |
| Tokens | HS256 JWT with `sub`, `role`, `ver`, `iat`, `exp`, `jti`; logout/password change/admin changes bump `token_version` |
| Authorization | Backend dependencies `CurrentUser` / `AdminUser`; listings filtered in the query by `owner_scope` (D11); reports and exports are admin-only |
| Login throttle | 5 failures / 15 minutes per email+IP; Redis sorted-set counter shared across workers, hashed key, in-process fail-safe with 30 s cooldown |
| PII at rest | `nrc_number`, `phone_number`, `address` and NRC digits encrypted with AES-256-GCM, field name bound as AAD (D32/D34); S3/MinIO encryption at rest recommended |
| PII in responses | Masking applied server-side after decryption for non-owner rows; reports use PII-minimised projections; logs/audit carry no customer values or secrets |
| Audit trail | Append-only `audit_logs`; every sign-in, upload, extraction, verification, RPA queue sync, account change, delete and report export is recorded |
| Soft delete | `deleted_at` timestamps; rows and stored blobs stay for the trail; queries filter `deleted_at: null` |
| RPA | Approved live records only; re-checked at claim time; credentials only in worker env/secret store; failure messages are exception class names only |
| Report exports | XLSX/PDF built from projections; `Content-Disposition: attachment`; `Cache-Control: no-store`; audited as `export`; PDF escapes special characters and limits cell length |
| Transport | TLS at Nginx (TLS 1.2/1.3), HTTP→HTTPS redirect; security headers on Nginx static responses and FastAPI responses; HSTS in production |
| Secrets | Only `.env` / deployment secret store; `.gitignore` excludes `.env`, selector profiles, certs and runtime data |

## Manual checks before go-live

1. Confirm no secrets are tracked: `git ls-files` must not include `.env`, `*.pem`,
   `*.key`, `rpa/selectors.json` or browser traces. Rotate anything ever committed.
2. Sign in as a General User and confirm:
   - only their own forms/customers/RPA logs are visible;
   - `/api/users`, `/api/audit`, `/api/reports/*` and `/api/rpa/sync` return 403;
   - another user's customer id returns 404.
3. Confirm an administrator can list all accounts, close/deactivate a user, and that
   the closed user's token stops working immediately.
4. Confirm login throttling across workers (Redis) and with Redis stopped (fail-safe),
   and that throttled attempts are audited.
5. Confirm report exports open in Excel/PDF readers and appear in the audit trail as
   `export`; verify no PII appears in reports or export audit details.
6. Confirm RPA never queues a draft/rejected/soft-deleted record:
   `POST /api/rpa/sync` only queues live `approved` records; worker re-checks approval
   before opening the portal.
7. Check response headers in production: `Strict-Transport-Security`,
   `Content-Security-Policy`, `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`,
   `Referrer-Policy: no-referrer`, `Permissions-Policy`.
8. Check Nginx: `server_tokens off`, only 80/443 public, MinIO/Redis/backend not
   published, request body limit 30 MB matches the 25 MB upload cap.
9. Test backup restore in a non-production environment and verify the encryption key
   backup works.
10. Review `docs/decisions/D44-security-deployment.md` and update it when controls
    change.

## Incident response quick steps

1. **Suspected credential leak** — rotate Atlas credentials, JWT secret (invalidates all
   sessions), S3 keys and RPA portal credentials; update `.env`/secret store and restart
   the stack.
2. **Suspected encryption-key leak** — rotate the encryption key by decrypting and
   re-encrypting customer records with a controlled script before deleting the old key;
   preserve audit logs.
3. **Compromised account** — deactivate/close it as administrator (bumps
   `token_version`), review `audit_logs` filtered by actor, and check RPA logs.
4. **Abuse / password guessing** — confirm 429 responses and audit `throttled` entries;
   block the source at the firewall if needed.
5. **Database or object-store outage** — `/health/db` returns 503; use the deployment
   rollback procedure and Atlas/MinIO backups. Never bypass audit logging.
6. Preserve evidence: export `audit_logs` (admin only) and copy container logs before
   restarting.
