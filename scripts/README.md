# Scripts

Developer and operations helpers. Nothing here contains secrets.

| Script | Purpose | Safe to re-run |
|--------|---------|----------------|
| `setup.ps1` | Create `.venv` and install backend + AI-engine dependencies (includes pytest-cov and Ruff via backend `dev` extras) | yes |
| `qa.py` | Run every release gate: tracked-file hygiene, Ruff, pytest + coverage floor, frontend unit tests/build/mocked E2E (D47) | yes |
| `check-db.py` | Ping Atlas and report whether the credentials are accepted | yes |
| `init-db.py` | Create the ten §6 collections and their indexes (D31) | yes |
| `new-secret.py` | Add missing `OPENFLOW_JWT_SECRET` / `OPENFLOW_FIELD_ENCRYPTION_KEY` to `backend/.env` | yes |
| `create-admin.py` | Create an account; the first run creates the administrator (§4.2) | no (one account per email) |

## Usage

```powershell
# environment
.\scripts\setup.ps1

# quality gates (all components; --skip-e2e if Chromium is not installed)
.\.venv\Scripts\python.exe scripts\qa.py

# database (run from backend/ so `.env` is found)
cd backend
..\.venv\Scripts\python.exe ..\scripts\check-db.py
..\.venv\Scripts\python.exe ..\scripts\init-db.py
..\.venv\Scripts\python.exe ..\scripts\new-secret.py

# approved training-pool export (admin password is asked for; keep the ZIP outside the repo)
..\.venv\Scripts\python.exe ..\scripts\export-training-pool.py --base-url https://bank-bbzh.onrender.com --email admin@mcb.com --output D:\temp\approved.zip

# accounts (password is asked for, never echoed)
..\.venv\Scripts\python.exe ..\scripts\create-admin.py --email admin@example.com --name "Admin" --branch Yangon
..\.venv\Scripts\python.exe ..\scripts\create-admin.py --email clerk@example.com --name "Clerk" --role user --branch Meiktila
```

`check-db.py` prints `PASS` or `FAIL` plus an error *type*; `init-db.py` prints the
collection and index counts. Neither prints the connection string, the username or the
password. `new-secret.py` prints only the names of the variables it adds and never
replaces an existing value.

Both database scripts read `backend/.env`, which is git-ignored. They never modify data
that already exists — `init-db.py` only creates what is missing.
