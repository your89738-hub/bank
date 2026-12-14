# Frontend — React + TypeScript

The visual language comes from `../ui-reference/` (D2, D8, D11), but no code is copied:
the React implementation is built from scratch (D3).

## Phase 1 scope

- Vite + React + TypeScript project.
- Development proxy to the backend (`/api`, `/health`).
- A minimal status screen that calls `GET /health`.

The admin dashboard is Phase 4. The user dashboard is its permission-reduced variant
(D11). The verification screen is designed in Phase 8 from the §5 flow (D16).

## Run

```powershell
npm install
npm run dev
```

`npm install` needs network access. If it is blocked, the source tree is still complete
and installable later.

## Build

```powershell
npm run build
```
