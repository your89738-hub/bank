# Testing deployment on Vercel (frontend) + Render (backend)

This is a **testing/pilot** procedure for a separate-frontend hosting pair. The normal
production path remains [`deployment.md`](deployment.md) (Ubuntu + Docker Compose +
Nginx on an approved server). Do not put real customer PII or real filled forms into a
Vercel/Render testing deployment until the bank has approved the hosting, region,
contracts, access controls and backups.

What changed in the code for this setup:

- `frontend/src/api.ts` reads `VITE_API_BASE_URL` and prefixes API/download URLs when
  set; when empty it keeps relative `/api/...` paths for the Vite proxy/Nginx.
- `backend/app/main.py` adds CORS middleware only for exact origins listed in
  `OPENFLOW_CORS_ALLOWED_ORIGINS` (comma-separated; https-only in production).
- `backend/Dockerfile` honours Render's `PORT`, `UVICORN_WORKERS` and
  `OPENFLOW_FORWARDED_ALLOW_IPS` environment variables while keeping the existing
  Compose/Nginx defaults.
- `frontend/vercel.json` sets the Vite build command and `dist` output directory.

## 1. Prerequisites

- Repository pushed to GitHub/GitLab reachable by Render and Vercel.
- MongoDB Atlas cluster; a Render Key Value/Redis (or Upstash Redis) TLS URL; an
  S3-compatible bucket such as Cloudflare R2 or AWS S3 for uploaded scans.
- Secrets ready: `OPENFLOW_JWT_SECRET` and `OPENFLOW_FIELD_ENCRYPTION_KEY` (generate
  with `python scripts/new-secret.py` from `backend/`; back up the field key).

## 2. Backend on Render

1. Create **New ? Web Service** from the repository.
2. Language/runtime: **Docker**.
   - **Root directory:** leave empty (repository root).
   - **Dockerfile path:** `Dockerfile` (the root copy added for hosts that default to
     the repo root) or `backend/Dockerfile` (same image/context). If you see
     `open Dockerfile: no such file or directory`, the service is using the default
     root path ? the committed root `Dockerfile` fixes it on the next deploy.
   - **Docker command:** leave empty; the image CMD uses `${PORT}` injected by Render.
   - **Health check path:** `/health`.
   - **Region:** Singapore (closest to Myanmar).
   - **Instance type:** paid always-on (free instances spin down and can be slow or
     unavailable during extraction). Start with at least 2 GB RAM; OpenCV/NumPy/
     Pillow live in the image and extraction is synchronous.
3. Add environment variables from `backend/.env.render.example`:
   - `OPENFLOW_ENVIRONMENT=production`
   - `OPENFLOW_MONGODB_URI`, `OPENFLOW_MONGODB_USER`, `OPENFLOW_MONGODB_PASSWORD`,
     `OPENFLOW_MONGODB_AUTH_SOURCE`, `OPENFLOW_MONGODB_DB`
   - `OPENFLOW_JWT_SECRET`, `OPENFLOW_FIELD_ENCRYPTION_KEY`
   - `OPENFLOW_REDIS_URL` (required in production mode; `rediss://` when TLS)
   - `OPENFLOW_STORAGE_BACKEND=s3` plus bucket/endpoint/region/access/secret keys
   - `OPENFLOW_AI_ENGINE_DIR=/app/ai-engine`
   - `OPENFLOW_CORS_ALLOWED_ORIGINS=https://<your-vercel-domain>` (add the Vercel URL
     after step 3; preview URLs differ per deployment and must be added explicitly)
   - `UVICORN_WORKERS=1`, `OPENFLOW_EXTRACTION_MAX_CONCURRENCY=1` on a small instance
   - Optional Gemini vision assist (D52, only when bank-authorised):
     `OPENFLOW_GEMINI_ENABLED=true`, `OPENFLOW_GEMINI_API_KEY=<secret>`,
     `OPENFLOW_GEMINI_MODEL=<model>`, `OPENFLOW_GEMINI_API_BASE=https://generativelanguage.googleapis.com/v1beta`,
     `OPENFLOW_GEMINI_FALLBACK_LOCAL=true`. The key stays in Render Environment
     Variables, never in the repo or the Vercel bundle.
   - Optional Roboflow-hosted EasyOCR workflow (D53, only when bank-authorised, and
     only one assist at a time): `OPENFLOW_ROBOFLOW_ENABLED=true`,
     `OPENFLOW_ROBOFLOW_API_KEY=<secret>`, `OPENFLOW_ROBOFLOW_WORKSPACE=aung-ko-minn`,
     `OPENFLOW_ROBOFLOW_WORKFLOW_ID=easyocr-demo`,
     `OPENFLOW_ROBOFLOW_API_BASE=https://serverless.roboflow.com`,
     `OPENFLOW_ROBOFLOW_FALLBACK_LOCAL=true`.
   - `OPENFLOW_FORWARDED_ALLOW_IPS=*` for the Render testing proxy; keep the image
     default `172.28.0.0/24` for the Docker-compose/Nginx deployment.
4. Deploy and note the service URL, for example
   `https://openflow-api.onrender.com`. Check:
   - `GET /health` -> `{"status":"ok",...}`
   - `GET /health/db` -> `{"status":"ok"}`
5. In MongoDB Atlas **Network Access**, allow Render outbound access for testing. Do
   not leave broad `0.0.0.0/0` access enabled longer than needed; use Render's static
   outbound IPs or narrow network rules where available.
6. From a machine with the backend virtualenv and the same Atlas credentials, run the
   idempotent database/index setup and create the first administrator:

   ```powershell
   cd backend
   ..\.venv\Scripts\python.exe ..\scripts\init-db.py
   ..\.venv\Scripts\python.exe ..\scripts\create-admin.py \
     --email admin@example.com --name "Administrator" --branch Yangon
   ```

   This creates all eleven collections including `training_samples` (D50).
7. Note: local disk storage (`OPENFLOW_STORAGE_BACKEND=local`) works only for a very
   brief smoke test because Render restarts/redeploys clear it. Use S3/R2 or a Render
   persistent disk (paid) so uploaded scans survive.

## 3. Frontend on Vercel

1. **Add New ? Project** from the same repository.
2. Configure:
   - **Root Directory:** `frontend`
   - **Framework Preset:** Vite (`frontend/vercel.json` also sets this)
   - **Build Command:** `npm run build`
   - **Output Directory:** `dist`
3. Add environment variable for Production (and Preview if testing previews):
   - `VITE_API_BASE_URL=https://openflow-api.onrender.com` (no trailing slash needed)
   - Vite inlines this at build time, so change it **before** building; redeploy after
     changing it.
4. Deploy and note the URL `https://<project>.vercel.app`.
5. Return to Render ? backend Environment and set:

   ```
   OPENFLOW_CORS_ALLOWED_ORIGINS=https://<project>.vercel.app
   ```

   Add comma-separated extra origins only for specific Vercel preview domains you are
   testing. Save; Render restarts the service. `https://` is required in production.

## 4. Smoke test (synthetic data only)

1. Open the Vercel URL, sign in with the test administrator, upload a **synthetic**
   PNG/JPEG scan, run extraction, verify/approve, and check Customers/Reports.
2. In browser DevTools Network, confirm API requests go to
   `https://openflow-api.onrender.com/api/...` and preflight `OPTIONS` responses carry
   only the configured `Access-Control-Allow-Origin`.
3. Check Render logs for startup validation errors (missing secrets, Redis URL, etc.)
   and `GET /health/db`.
4. Test logout/reload, report export download (the blob request uses the same base URL)
   and a rejected upload. Do not enable real customer data or RPA until the full
   production runbook and approvals are complete.

## 5. Troubleshooting

- **CORS error in browser:** the frontend origin must exactly match an entry in
  `OPENFLOW_CORS_ALLOWED_ORIGINS` (scheme + host, no path, no trailing slash; `https`
  only in production). Vercel preview hostnames change per deployment.
- **API calls go to the Vercel domain `/api/...`:** `VITE_API_BASE_URL` was missing at
  build time; set it and redeploy the frontend.
- **Backend fails at startup:** in production mode `validate_production()` requires a
  valid JWT secret, MongoDB URI/credentials, 32-byte base64 field key and Redis URL;
  S3 credentials are required when `OPENFLOW_STORAGE_BACKEND=s3`.
- **Uploaded scans vanish after redeploy (`FileNotFoundError` / 404):** Render local
  disk is ephemeral; metadata stays in Atlas but the stored image bytes disappear with
  the old container. Switch to S3/R2 storage (or a paid persistent disk) and re-upload
  test scans; scans created before the switch cannot be recovered from Render.
- **RPA:** this deployment does not include the Playwright RPA worker. Keep RPA off
  until its selectors/credentials/sandbox are available; run it later as a separate
  background worker/server per [`rpa.md`](rpa.md).
