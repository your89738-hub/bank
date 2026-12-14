# Backend — FastAPI

Business logic for authentication, records, validation, the verification workflow and
RPA dispatch. Field extraction itself belongs to `../ai-engine/`.

## Phase 1 scope

- Application skeleton and configuration.
- `GET /health` for readiness checks.
- Test harness wired to the app.

Database connection is Phase 2; authentication is Phase 3.

## Run

```powershell
..\.venv\Scripts\uvicorn.exe app.main:app --reload
```

## Test

```powershell
..\.venv\Scripts\python.exe -m pytest
```

## Layout

```
app/api/       routes and request/response schemas
app/core/      configuration, security, permissions
app/models/    MongoDB document models
app/services/  business logic
app/workers/   Celery tasks
tests/         unit and integration tests
```
