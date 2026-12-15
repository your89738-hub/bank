# Backend — FastAPI

Business logic for authentication, records, validation, the verification workflow and
RPA dispatch. Field extraction itself belongs to `../ai-engine/`.

## Implemented so far

**Phase 1** — application skeleton, configuration, `GET /health`, test harness.

**Phase 2** — MongoDB Atlas connection and schema (D31):

- `app/core/db.py` — async client for FastAPI, sync client for Celery.
- `app/core/schema.py` — the ten §6 collections and their indexes.
- `app/models/` — document shapes; `CustomerFields` is exactly the eight §6.1 fields (D10).
- `GET /health/db` — readiness probe; returns 503 and an error *type*, never the URI.

Authentication is Phase 3. Field-level encryption of customer data ships in Phase 3,
before any real customer record is stored (D32).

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

## Commands

```powershell
# run
..\.venv\Scripts\uvicorn.exe app.main:app --reload

# tests (no network; the database is stubbed)
..\.venv\Scripts\python.exe -m pytest

# lint
..\.venv\Scripts\ruff.exe check .

# create collections and indexes in Atlas (idempotent)
..\.venv\Scripts\python.exe ..\scripts\init-db.py

# check the connection only
..\.venv\Scripts\python.exe ..\scripts\check-db.py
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
