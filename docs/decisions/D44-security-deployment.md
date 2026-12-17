# D44 — Security hardening and deployment topology (Phase 10)

**Date:** 2026-12-17
**Status:** Accepted — partially refined by [D45](D45-security-hardening.md) (strict CSP
without `'unsafe-inline'`, authenticated Redis, encrypted MinIO, pinned compose subnet,
production config validation).

## Decision

**Login throttle (completes D33).** `app/core/throttle.py` is an async `LoginThrottle`
whose primary shared store is a Redis sorted set (one key per email+IP, keyed by SHA-256
so Redis never stores the email). Sliding window: 5 failures per 15 minutes by default
(`OPENFLOW_LOGIN_MAX_FAILURES`, `OPENFLOW_LOGIN_WINDOW_SECONDS`). The in-process store
is always maintained as a **fail-safe**: if the optional `redis` package is missing,
Redis is slow (0.5 s timeout) or unavailable, sign-in still works and is still throttled
per worker; a 30-second cooldown avoids adding Redis latency to every request while it is
down. `redis` is an optional backend extra, and `aclose()` is called on shutdown.

**Security headers.** `app/core/security_headers.py` is a pure-ASGI middleware applied
to every backend response (including errors and downloads): `X-Content-Type-Options:
nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy: no-referrer`, a restrictive
`Permissions-Policy`, COOP/CORP `same-origin` and a same-origin CSP. `Strict-Transport-Security`
is added only when `OPENFLOW_ENVIRONMENT=production`. Existing route headers are
preserved. *(Refined by D45: the CSP no longer allows `'unsafe-inline'`; the frontend
ships no inline styles or scripts.)*

**Deployment topology.** Ubuntu Server runs Docker Compose (`infra/docker-compose.prod.yml`):

- `web`: Nginx gateway (`infra/nginx/openflow.conf`) serving the Vite build over TLS
  1.2/1.3, redirecting HTTP→HTTPS, adding static security headers and proxying `/api`
  and `/health` to `backend`. It overwrites `X-Forwarded-For` with the real client
  address, caps request bodies at 30 MB and exposes only ports 80/443.
- `backend`: multi-stage image from `backend/Dockerfile` (build context repo root) with
  `backend/` + `ai-engine/`, optional `storage`/`redis` extras, non-root user and
  healthcheck; Uvicorn runs 2 workers behind Nginx.
- `redis` and `minio` (+ `minio-init` bucket creation): internal network only. MinIO is
  used for form images (`OPENFLOW_STORAGE_BACKEND=s3`).
- MongoDB Atlas remains external.

Secrets stay in `backend/.env` / `infra/.env` or a deployment secret store; templates are
`backend/.env.production.example` and `infra/.env.example`. `.dockerignore` keeps `.env`
files, runtime data, selectors, certs and node_modules out of build contexts.

**Verification.** Backend tests cover throttle (local, shared Redis, fail-safe/timeout,
missing package, hashed keys), security headers, admin-only reports, export validity
and audit, RPA guardrails and the existing authz/PII suite. Runbooks are
`docs/runbooks/deployment.md`, `security.md` and `rpa.md`.

## Consequences

`scripts/init-db.py` remains the schema/index step and must be run after deploying a
release that adds indexes (`uq_form_id`, `rpa_logs` indexes). Real server hostname, DNS
and TLS certificate issuance are deployment-time inputs; templates are complete but
not live-verified against a production host or the real RPA portal from this machine.
