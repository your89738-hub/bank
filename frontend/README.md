# Frontend — React + TypeScript

The visual language comes from `../ui-reference/` (D2, D8, D11), but no code is copied:
the React implementation is built from scratch (D3).

## Phase 1 scope

- Vite + React + TypeScript project.
- Development proxy to the backend (`/api`, `/health`).
- A minimal status screen that calls `GET /health`.

The admin dashboard is Phase 4. The user dashboard is its permission-reduced variant
(D11). Phase 8 adds the step-8 verification screen inside the Uploads preview: the scan
beside an editable grouped 45-field M CB form with confidence, issues, read-only branch
and approve/reject actions (D16, D41, D48). Optional fields may be blank, fixed
vocabularies use selects, and `phone_number` stays editable text. Fields read below 0.75
confidence (or flagged `low_confidence_read`) get an amber badge and row highlight so the
operator checks them against the scan (D46).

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

`npm run build` runs `tsc --noEmit` and the Vite production build.

## Unit tests

```powershell
npm test
```

Vitest (Node environment) covers `src/format.ts` and the API wrapper in `src/api.ts`
(token storage, auth header, query filtering, upload, 401 handling/unsubscribe, error
parsing, network failure, 204 and binary responses, report export URLs). This is a
unit gate only; there is no frontend coverage threshold (D47).

## Phase 9 and 10 pages

- **RPA activity** (`/rpa`, all signed-in users; `src/pages/RpaPage.tsx`) — summary
  cards and attempt log scoped by the backend. Administrators see all attempts and the
  **Sync approved queue** button.
- **Reports** (`/reports`, administrators only; `src/pages/ReportsPage.tsx`) — tabs for
  Daily Processing, Monthly Processing, User Activity, Extraction Accuracy and RPA
  Success & Failure; period controls, summary metrics, section tables with totals and
  notes, and Excel/PDF export downloads (the backend audits each export).

The production build in `Dockerfile` is served by Nginx with the gateway config in
`../infra/nginx/openflow.conf`; `npm run build` type-checks and bundles the app.

## UI E2E (mocked backend)

Playwright drives the real app against an in-browser fake of `/api/**` (`e2e/mock-api.ts`),
so this gate needs no backend, database or Docker. It covers sign-in/session handling,
administrator and general-user navigation, upload → extraction → approve/reject,
low-confidence field highlighting, and reports tabs, period validation and Excel/PDF
downloads.

```powershell
npx playwright install chromium   # once per machine
npm test                          # Vitest unit tests
npm run build
npm run test:e2e
```

Real-stack E2E against Atlas, Redis, MinIO and the RPA worker remains a separate gate.
The full repository gate runner is `..\.venv\Scripts\python.exe ..\scripts\qa.py`; see
`../docs/QA.md`.
