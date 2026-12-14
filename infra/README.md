# Infrastructure

Local dependencies and, from Phase 10, the deployment topology.

## Local services

```powershell
copy .env.example .env
docker compose up -d
```

| Service | Port | Purpose |
|---------|------|---------|
| Redis | 6379 | Celery broker and result backend |
| MinIO | 9000 / 9001 | S3-compatible form-image storage |

MongoDB Atlas is the database (not containerised). The connection string goes in
`OPENFLOW_MONGODB_URI`.

Secrets live in `.env` or a deployment secret store — never in this folder's tracked
files.
