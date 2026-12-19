# Deployment runbook (Ubuntu Server + Docker + Nginx)

Phase 10 (D44, hardened by D45). The production stack is
`infra/docker-compose.prod.yml`:

- **web** — Nginx gateway (`infra/nginx/openflow.conf` + `security-headers.conf`)
  serving the React build over TLS and proxying `/api` and `/health` to the backend.
- **backend** — FastAPI (2 Uvicorn workers), built from `backend/Dockerfile` with the
  local AI engine (`ai-engine/`); trusts proxy headers only from the pinned compose
  subnet `172.28.0.0/24`.
- **redis** — internal-only, password-authenticated shared failed-login throttle
  (D33/D44/D45).
- **minio** + **minio-init** — internal-only S3-compatible form-image storage; the
  init container creates the `openflow-forms` bucket and sets default SSE-S3
  encryption.
- MongoDB Atlas stays external.

The RPA worker is not part of this compose file: it needs Playwright, bank-portal
credentials and an on-site network path. Run it separately with the procedure in
[`rpa.md`](rpa.md).

## 1. Server preparation

- Ubuntu Server 22.04/24.04 LTS, Docker Engine + Compose plugin installed, outbound
  HTTPS allowed to MongoDB Atlas and the OS package mirrors.
- DNS `A`/`AAAA` record for the chosen hostname pointing at the server.
- Firewall: allow TCP 22 (restricted), 80 and 443 only. Do not publish 8000, 6379, 9000
  or 9001.
- Create a non-root deploy user in the `docker` group.

## 2. Checkout and secrets

```bash
sudo mkdir -p /opt/openflow && sudo chown "$USER" /opt/openflow
git clone <repository-url> /opt/openflow
cd /opt/openflow

cp backend/.env.production.example backend/.env
cp infra/.env.example infra/.env
chmod 600 backend/.env infra/.env
```

Fill in:

- `backend/.env`: Atlas URI and credentials, and generate `OPENFLOW_JWT_SECRET` and
  `OPENFLOW_FIELD_ENCRYPTION_KEY` with `python scripts/new-secret.py` from `backend/`.
  Set the MinIO S3 access key/secret to match `infra/.env`. Use a long random
  `OPENFLOW_FIELD_ENCRYPTION_KEY` and back it up **outside** the server with the
  database backup; losing it makes existing customer PII unreadable. The compose file
  overrides `OPENFLOW_REDIS_URL` and the MinIO endpoint/bucket at runtime; tune
  `OPENFLOW_LOGIN_MAX_KEYS`, `OPENFLOW_EXTRACTION_MAX_CONCURRENCY`, and
  `OPENFLOW_REPORT_MAX_ROWS` as needed.
- `infra/.env`:
  - `MINIO_ROOT_USER`, a strong `MINIO_ROOT_PASSWORD`, and optionally `MINIO_BUCKET`
    (must match `OPENFLOW_STORAGE_BUCKET`, default `openflow-forms`);
  - `REDIS_PASSWORD` — required by the prod compose file; use URL-safe characters
    (for example `openssl rand -hex 24`) because it is embedded in the Redis URL;
  - `MINIO_KMS_SECRET_KEY` — required; format `<key-name>:<base64 of exactly 32 random
    bytes>` (for example `openflow-sse:$(openssl rand -base64 32)`), and
    `MINIO_KMS_KEY_NAME` (default `openflow-sse`). Back this key up separately: stored
    scans cannot be read without it.

`Settings.validate_production()` runs at backend startup and refuses to start when a
required production secret/endpoint is missing, a placeholder remains, or the key is
not a 32-byte base64 value. Production also disables `/docs`, `/redoc` and
`/openapi.json`.

Never put `.env` files, selector profiles or TLS private keys in git.

## 3. TLS certificates

Place the certificate chain and key at:

```
infra/nginx/certs/fullchain.pem
infra/nginx/certs/privkey.pem
```

Use a CA-issued certificate (for example Let's Encrypt via certbot/acme.sh) with the
webroot `infra/nginx/acme/` for `/var/www/certbot`. For a smoke test only, a
self-signed certificate works:

```bash
mkdir -p infra/nginx/certs infra/nginx/acme
openssl req -x509 -nodes -newkey rsa:2048 -days 7 \
  -keyout infra/nginx/certs/privkey.pem \
  -out infra/nginx/certs/fullchain.pem \
  -subj "/CN=openflow.example.com"
```

HTTP (port 80) only redirects to HTTPS, apart from ACME challenges. Renew certificates
outside compose (for example a certbot timer) and run
`docker compose -f infra/docker-compose.prod.yml exec web nginx -s reload`.

## 4. Database, encryption role and first administrator

Run once per environment, from the repo root with the backend virtualenv (or a
temporary container built from `backend/Dockerfile`):

```bash
cd backend
../.venv/bin/python ../scripts/init-db.py
../.venv/bin/python ../scripts/create-admin.py \
  --email admin@example.com --name "Administrator" --branch Yangon
```

`init-db.py` is idempotent and creates all eleven collections (including D50 `training_samples`) plus every index, including
`uq_form_id` and `rpa_logs` indexes added in Phases 8–9. Run it again after pulling a
release that adds indexes. There is no public registration; accounts are created by the
administrator or `create-admin.py`.

**Database roles (D45).** Use a migration/admin Atlas user for `init-db.py` and
`create-admin.py`, and a separate application user in `backend/.env` that can read and
insert but cannot update/delete/drop `audit_logs` (for example a custom role with
`read` + `insert` only). This enforces the append-only audit trail at the database.

**Legacy PII re-encryption (D45).** D45 extended encryption to `full_name`,
`date_of_birth` and verification notes. If the database has rows written before D45,
run from `backend/` after deploying the new code and backing up:

```bash
../.venv/bin/python ../scripts/reencrypt-pii.py --dry-run
../.venv/bin/python ../scripts/reencrypt-pii.py
../.venv/bin/python ../scripts/reencrypt-pii.py   # verify: all changed=0
```

The script is idempotent, encrypts only plaintext values, and prints counts only.

## 5. Start and verify

```bash
mkdir -p infra/nginx/certs infra/nginx/acme
docker compose -f infra/docker-compose.prod.yml --env-file infra/.env config
docker compose -f infra/docker-compose.prod.yml --env-file infra/.env up -d --build
docker compose -f infra/docker-compose.prod.yml ps
```

Verify:

```bash
curl -fsS https://<hostname>/health
curl -fsS https://<hostname>/health/db    # {"status":"ok"} only
curl -sI https://<hostname>/ | grep -Ei 'strict-transport|content-security|x-frame|x-content-type'
curl -sI https://<hostname>/api/auth/me | grep -Ei 'strict-transport|x-frame|cache-control'
curl -s -o /dev/null -w '%{http_code}\n' https://<hostname>/docs   # expect 404
```

Then sign in as the administrator in a browser, upload a real form, run extraction,
verify/approve it, check **Reports** exports (Excel and PDF), and confirm the export
appears in **Audit trail**.

Smoke checks for security and backups:

- HTTP port 80 redirects to HTTPS, TLS 1.2/1.3 only.
- Nginx adds security headers to static responses and the backend adds them to `/api`;
  headers are not duplicated, CSP has no `'unsafe-inline'`, `/api` responses carry
  `Cache-Control: no-store`.
- Login five times with a wrong password → HTTP 429 on the sixth; the counter is shared
  across both backend workers while Redis is healthy. Rapid bursts also hit Nginx's login
  `limit_req`.
- `docker compose ... exec redis redis-cli ping` fails without the password, and the
  authenticated healthcheck is `healthy`.
- Stop Redis briefly: login still works and is still throttled in-process (fail-safe);
  restart Redis after the 30-second cooldown.
- MinIO bucket encryption: from a temporary `minio/mc` container on the compose network,
  `mc encrypt info local/openflow-forms` reports SSE-S3; new uploads are encrypted.
- `GET /api/reports/...` and `/api/reports/.../export` return 403 for a General User.
- MinIO console is unreachable from the public internet; reach it only through
  `ssh -L 9001:127.0.0.1:9001` if needed (or `docker compose exec`/exec into the
  internal network).

## 6. Operations

- **Logs**: `docker compose -f infra/docker-compose.prod.yml logs -f backend web`.
- **Restart/upgrade**: pull the new commit, rebuild
  `docker compose ... up -d --build`, then run `init-db.py` if the release adds
  indexes and `reencrypt-pii.py` if it adds encrypted fields. Check `/health/db` and
  the audit trail after every upgrade.
- **Backups**: enable Atlas continuous/cloud backups, copy the `minio-data` volume or
  bucket contents regularly, and store `OPENFLOW_FIELD_ENCRYPTION_KEY` **and**
  `MINIO_KMS_SECRET_KEY` in the secret manager with the backup. Without them, stored
  PII and scans cannot be read. Test a restore into a non-production database.
- **Updates**: rebuild base images monthly. Redis is pinned to `7.4-alpine`; MinIO and
  `minio/mc` publish mutable release tags, so review and pin their digests before
  production. Review OS security updates.
- **Time**: keep the server on UTC; reports convert to `Asia/Yangon` (UTC+06:30)
  consistently.
- **Resources**: the compose stack runs on general-purpose CPU only (D6). The AI engine
  runs inside the backend container under `OPENFLOW_EXTRACTION_MAX_CONCURRENCY`
  (default 2 per worker); monitor CPU/memory and add a second backend replica behind
  Nginx only after moving shared state out of process (Redis throttle is already
  shared; Mongo/MinIO are external).

## 7. Rollback

Images are built from the current checkout. To roll back:

1. `git checkout <previous-tag-or-commit>`.
2. Rebuild with `docker compose -f infra/docker-compose.prod.yml --env-file infra/.env up -d --build`.
3. Database migrations are index-only and additive; do not delete collections or
   indexes to roll back. Restore from the Atlas/MinIO backup only if data was corrupted.
4. **Important:** after running `reencrypt-pii.py`, rolling back to pre-D45 code cannot
   read `full_name`/`date_of_birth` ciphertext or encrypted verification notes. Restore
   the pre-upgrade database backup (or keep a D45-compatible release) if you must roll
   back past D45.

## 8. Local container build check (optional)

From the repo root:

```bash
docker build -f backend/Dockerfile -t openflow-backend .
docker build -f frontend/Dockerfile -t openflow-web .
```

The Nginx config can be checked with `nginx -t` inside a temporary container after
placing certificates at the paths listed above.
