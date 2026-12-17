# Infrastructure

Local dependencies (`docker-compose.yml`) and the production topology
(`docker-compose.prod.yml`, Nginx config, Dockerfiles in `backend/` and `frontend/`).
Hardened in D45: authenticated Redis, MinIO SSE-S3, loopback-only local ports, pinned
compose subnet, `no-new-privileges`, and a static-only Nginx security-headers snippet.

## Local services

```powershell
copy .env.example .env
docker compose up -d
```

| Service | Port | Purpose |
|---------|------|---------|
| Redis | `127.0.0.1:6379` | Password-authenticated shared login throttle (optional locally; in-process fallback works without it) |
| MinIO | `127.0.0.1:9000 / 9001` | S3-compatible form-image storage with SSE-S3 default encryption |

Local Redis requires the development password `openflow-dev` unless `REDIS_PASSWORD`
is set in `.env` (then update `OPENFLOW_REDIS_URL` in `backend/.env` to match:
`redis://:<password>@localhost:6379/0`). Local MinIO uses a public development
placeholder `MINIO_KMS_SECRET_KEY` when empty; replace it for any shared environment.
The `minio-init` container creates the bucket and sets default `sse-s3` encryption.

MongoDB Atlas is the database (not containerised). The connection string goes in
`OPENFLOW_MONGODB_URI` in `backend/.env`.

## Production stack (Ubuntu Server + Docker + Nginx)

```bash
cp backend/.env.production.example backend/.env
cp infra/.env.example infra/.env
# fill secrets (never commit), place TLS certs in infra/nginx/certs/
docker compose -f infra/docker-compose.prod.yml --env-file infra/.env up -d --build
```

`infra/.env` must define `MINIO_ROOT_USER`, `MINIO_ROOT_PASSWORD`,
`REDIS_PASSWORD` (URL-safe; used in the authenticated Redis URL),
`MINIO_KMS_SECRET_KEY` (`<key-name>:<base64 32 bytes>`; back it up), and optionally
`MINIO_BUCKET` and `MINIO_KMS_KEY_NAME`. The production compose file refuses to start
without the required values and `backend` fails fast at startup when application secrets
are missing or placeholders.

| Container | Network exposure | Purpose |
|-----------|------------------|---------|
| `web` (Nginx) | public 80/443 | React build over TLS, static security headers via `nginx/security-headers.conf`, login `limit_req`, proxies `/api` and `/health` to `backend` |
| `backend` | internal 8000 | FastAPI, 2 workers, local AI engine, trusts proxy headers only from `172.28.0.0/24` |
| `redis` | internal 6379 | Password-authenticated failed-login throttle shared across workers |
| `minio` + `minio-init` | internal 9000/9001 | Form-image storage (SSE-S3), bucket creation/encryption setup |

All services set `no-new-privileges`; the compose network is pinned to
`172.28.0.0/24`. Redis is pinned to `7.4-alpine`; MinIO and `minio/mc` publish mutable
tags, so pin their digests in `docker-compose.prod.yml` before production.

Nginx sets security headers only on static locations; proxied API responses receive the
same headers (plus `Cache-Control: no-store`) from the backend middleware. CSP is strict
with no `'unsafe-inline'`.

Production database access should use an application Atlas user restricted to
`read` + `insert` (no update/delete/drop) so `audit_logs` is append-only at the database,
with a separate admin/migration user for `scripts/init-db.py`, `scripts/create-admin.py`
and `scripts/reencrypt-pii.py`.

The full procedure, verification checks, backups and rollback are in
[`../docs/runbooks/deployment.md`](../docs/runbooks/deployment.md). Security checks are
in [`../docs/runbooks/security.md`](../docs/runbooks/security.md); RPA worker operations
are in [`../docs/runbooks/rpa.md`](../docs/runbooks/rpa.md). Decisions are recorded in
[`../docs/decisions/D44-security-deployment.md`](../docs/decisions/D44-security-deployment.md)
and [`../docs/decisions/D45-security-hardening.md`](../docs/decisions/D45-security-hardening.md).

Docker build contexts:
- `docker build -f backend/Dockerfile -t openflow-backend .`
- `docker build -f frontend/Dockerfile -t openflow-web .`

Secrets live in `.env` or a deployment secret store — never in this folder's tracked
files. TLS certificates, ACME challenges and selector profiles are git-ignored and
excluded from Docker build contexts by the root `.dockerignore`.
