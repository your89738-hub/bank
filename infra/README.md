# Infrastructure

Local dependencies (`docker-compose.yml`) and the production topology
(`docker-compose.prod.yml`, Nginx config, Dockerfiles in `backend/` and `frontend/`).

## Local services

```powershell
copy .env.example .env
docker compose up -d
```

| Service | Port | Purpose |
|---------|------|---------|
| Redis | 6379 | Shared login throttle (optional locally; in-process fallback works without it) |
| MinIO | 9000 / 9001 | S3-compatible form-image storage |

MongoDB Atlas is the database (not containerised). The connection string goes in
`OPENFLOW_MONGODB_URI` in `backend/.env`.

## Production stack (Ubuntu Server + Docker + Nginx)

```bash
cp backend/.env.production.example backend/.env
cp infra/.env.example infra/.env
# fill secrets (never commit), place TLS certs in infra/nginx/certs/
docker compose -f infra/docker-compose.prod.yml --env-file infra/.env up -d --build
```

| Container | Network exposure | Purpose |
|-----------|------------------|---------|
| `web` (Nginx) | public 80/443 | React build over TLS, proxies `/api` and `/health` to `backend` |
| `backend` | internal 8000 | FastAPI, 2 workers, local AI engine |
| `redis` | internal 6379 | Failed-login throttle shared across workers |
| `minio` + `minio-init` | internal 9000/9001 | Form-image storage and bucket creation |

The full procedure, verification checks, backups and rollback are in
[`../docs/runbooks/deployment.md`](../docs/runbooks/deployment.md). Security checks are
in [`../docs/runbooks/security.md`](../docs/runbooks/security.md); RPA worker operations
are in [`../docs/runbooks/rpa.md`](../docs/runbooks/rpa.md).

Docker build contexts:
- `docker build -f backend/Dockerfile -t openflow-backend .`
- `docker build -f frontend/Dockerfile -t openflow-web .`

Secrets live in `.env` or a deployment secret store — never in this folder's tracked
files. TLS certificates, ACME challenges and selector profiles are git-ignored.
