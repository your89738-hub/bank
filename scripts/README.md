# Scripts

Developer and operations helpers. Nothing here contains secrets.

| Script | Purpose |
|--------|---------|
| `setup.ps1` | Create `.venv` and install backend + AI-engine dependencies |

## Usage

```powershell
.\scripts\setup.ps1
```

The script is idempotent: it reuses an existing `.venv`.
