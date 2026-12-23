# OpenFlow AI — Banking Automation System Architecture

**Status:** Authoritative specification — dictated by the product owner.
**Documented:** 2026-11-27
**Revision:** v2.21 (2026-12-23 - D56: camera-only scan intake in the browser UI)
**Rule of this document:** This file is the reference every later change must match.
Phase 1 began on 2026-12-14 (D29). Before that, the repository contained only this
specification and the Flask/Bootstrap visual sample (D2), which is not the target
implementation.

---

## Binding decisions

| # | Decision | Date |
|---|----------|------|
| D1 | **No code.** Nothing is implemented against this specification yet. Documentation only. **Superseded by D29 (2026-12-14):** implementation started with Phase 1. | 2026-11-27 |
| D2 | The current UI design (`templates/index.html`, `static/style.css`, `static/app.js`) is taken as a **visual sample only** — layout, navigation, colour language, panel shapes. | 2026-11-27 |
| D3 | Everything beyond that visual reference is built from scratch following §5 (processing workflow), §6 (collections), §7 (stack) and §9 (phases). No Flask, no Bootstrap, no MySQL, no SQLite, no vanilla JS carries into the target system. | 2026-11-27 |
| D4 | **Unnecessary files are deleted, not carried.** Removed 2026-11-27 after verifying each was orphaned: `main.py` (PyCharm boilerplate, no importer), `banking_demo.db` (0 rows, no importer), empty `uploads/` (recreated at runtime), `__pycache__/` (stale bytecode). | 2026-11-27 |
| D5 | The repository is organised **systematically and separately** (စနစ်တကျ သီးသန့်). The UI sample is quarantined in `ui-reference/` and is not the application; no target code imports from it. | 2026-11-27 |
| D6 | **"Local AI" means pip-installable Python packages on general-purpose CPU only.** No dedicated accelerators, no GPU servers, no inference appliances. OpenCV, PaddleOCR, PyTorch/TrOCR and the validation code are ordinary Python dependencies running on the same Ubuntu server class as §7's deployment line. It does not mean a separate AI service or a model-hosting platform. **Amended by D52/D53 then rescinded by D54 (2026-12-23):** the cloud AI assists were removed; all AI runs locally. | 2026-11-27 |
| D7 | ~~**There is no administrator role — user-side only.**~~ **RESCINDED by D9 on the same day.** Kept for history: §4.2 Administrator was deleted 2026-11-27 and restored 2026-11-27. | 2026-11-27 |
| D8 | **The user follows the sample UI design as it is.** No redesign, no new layout language. The React frontend reproduces `ui-reference/` — sidebar sections, topbar, panels, card row, tables, modal, toast, palette and spacing — and the user gets the screens the sample already shows. §7.1's mapping table is therefore a build list, not an inspiration board. **Partly superseded by D11 (2026-12-07):** the sample is the **admin** dashboard at full scope; the General User gets a permission-reduced version of the same visual language. | 2026-11-27 |
| D9 | **The administrator tier is restored — D7 is rescinded.** An admin dashboard is part of the system, account opening is performed by the admin only, and the admin dashboard shows every user's entries in full detail. See §4.2. *(Scope narrowed by D12: "account opening" means system user accounts only; customer bank-account records stay in the user's workflow.)* | 2026-11-27 |

| # | Decision | Date |
|---|----------|------|
| D10 | **Authoritative customer field list (closes Q3).** `customers` and `extracted_data` use exactly eight fields: full name, NRC number, date of birth, phone number, address, branch, account type, initial deposit. The earlier UI modal's three fields are a subset, not the list. See §6.1. Extended by D48 (2026-12-18) to 45 fields. | 2026-12-07 |
| D11 | **Dashboard split (closes Q18).** The `ui-reference/` sample is the **admin dashboard** at full scope. The General User gets a permission-reduced version over the **same visual language** — own summary figures and own records only. No second design is needed. See §4.1, §7.1.2. | 2026-12-07 |
| D12 | **"Account opening" means system user accounts (closes Q17, Reading A).** The admin creates and manages staff logins only. Customer bank-account opening records stay in the user's workflow: the user fills, verifies and corrects them (§5 step 8). Admin does not approve bank-account records. | 2026-12-07 |
| D13 | **Branch is fixed to the uploader (closes Q2).** `branch` is not read from the form by OCR; it is taken from the profile of the user who uploads/submits the record. The four values remain Meiktila / Mandalay / Yangon / Naypyidaw. | 2026-12-07 |
| D14 | **Detail view shows the original scan (closes Q19).** The admin's per-record detail view shows the scanned form image next to the extracted/verified values. The same layout serves the user's step-8 verification screen. | 2026-12-07 |
| D15 | **Dead controls are deleted, not reproduced (closes Q16).** Any interactive control with no backend behaviour behind it is removed rather than carried as decoration. The workflow strip stays as a non-interactive status display, and "View all" becomes a working link to the user's own full list. | 2026-12-07 |
| D16 | **Verification screen is designed from the §5 flow (closes Q15).** D8 is lifted for the step-8 screen only. It is designed from the workflow: scanned page beside the fields of §6.1 (eight originally; 45 under D48), per-field confidence, accept/reject/correct, then save. The rest of the UI still follows the sample. | 2026-12-07 |
| D17 | **The form corpus comes from anonymised real forms (closes the source half of Q9).** Forms are collected with customer consent and stripped of identifying fields before use. Under D18 the corpus is used for **evaluation/regression**, not training; D20 fixes its size. | 2026-12-07 |
| D18 | **Structured-form extraction, no handwriting model (resolves R2, closes Q8).** OpenCV locates the form's field boxes. Recognition is limited to digits, checkboxes and a fixed vocabulary (branch, account type); full name and address are entered or corrected by the user. No Burmese handwriting model is trained. **Amended by D51 (2026-12-18):** selected manual text fields may receive local Burmese handwriting suggestions with mandatory human verification; the rest of D18 stays in force. The D52/D53 cloud assists were **rescinded by D54 (2026-12-23)**, so no external AI API is used. Human verification (§5 step 8) stays mandatory. | 2026-12-07 |
| D19 | **Target repository tree approved (closes Q6).** The monorepo is split into `docs/`, `frontend/`, `backend/`, `ai-engine/`, `rpa/`, `infra/`, `ui-reference/` and `scripts/`. This is the Phase 1 build target; no folders are created until implementation starts. | 2026-12-07 |
| D20 | **Evaluation corpus size fixed (closes Q9).** 200 anonymised forms, 50 per branch, reviewed by two people; 20% are double-labelled to measure agreement. The corpus is for evaluation/regression under D18, not training. | 2026-12-07 |
| D21 | **Volume target fixed (closes R4).** The design target is 300 forms/day, with the sample's 286-form day as the reference. The §7.3 CPU calculation stands as a conservative bound; structured extraction (D18) should cost less per form. | 2026-12-07 |
| D22 | **Account class is a `users.role` enum (closes Q13).** `users.role` holds `admin` or `user`. The `roles` collection stays in the schema for future permission bundles; it is not the source of the admin bit. | 2026-12-07 |
| D23 | **Sections 1–2 stay reserved (closes Q1).** No content was dictated for them; the numbering is not shifted so existing references stay valid. | 2026-12-07 |
| D24 | **The Flask sample files stay until React exists (closes Q5).** `ui-reference/app.py` and `config.py` remain so the sample renders; they are deleted with `ui-reference/` once the React frontend is in place. | 2026-12-07 |
| D25 | **Dead environments are replaced in Phase 1 (closes Q7).** The two broken virtualenvs are deleted and recreated with Python 3.11 (compatible with the AI stack); `.idea/` is repointed then. *(Interpreter deviation recorded in D30.)* | 2026-12-07 |
| D26 | **Evaluation samples are anonymised and deleted after use (closes R3).** Forms are stripped of identifying fields before upload, stored separately from production data, used only for evaluation/regression, and deleted when the evaluation is done. | 2026-12-07 |
| D27 | **One form template for all branches (settles the Phase 6 template question).** All four branches use the same printed account-opening form and the same field-box layout. `branch` is a data value taken from the uploader (D13), not a separate form. A new template version is needed only if the bank changes the printed form, and it is versioned together with its field-box definition. | 2026-12-09 |
| D28 | **The accuracy threshold is set by measurement, not guessed (settles the Phase 6 gate).** No numeric threshold is fixed yet. Phase 1.5 runs the pipeline over the 200-form corpus (D20) and reports per-field accuracy separately — field-box detection, digit fields (date of birth, phone, initial deposit) and checkbox/vocabulary (account type). The acceptance threshold is then set from that baseline and the branch's tolerance for manual correction; until it is recorded here, evaluation reports raw per-field accuracy rather than pass/fail. | 2026-12-09 |
| D29 | **Implementation started (supersedes D1).** Phase 1 began on 2026-12-14: the D19 repository tree was created, the dead virtualenvs were removed and replaced, and baseline scaffolding was added for backend, frontend, AI engine, RPA, infrastructure and scripts. Only Phase 1 is implemented; no pipeline or business feature exists yet. | 2026-12-14 |
| D30 | **The Phase 1 environment uses Python 3.14.8 (deviation from D25).** Python 3.11 is not installed on this machine and no installer is available offline. The environment is recreated with Python 3.11 before Phase 6 if the extraction stack requires it; the source tree is version-independent. | 2026-12-14 |
| D31 | **MongoDB schema conventions (settles the shape §6 left open).** MongoDB Atlas is connected (cluster `bank`, database `openflow`). Every collection carries `created_at`, `updated_at` and `deleted_at`; deletion is a timestamp, never a document removal (§4.3), and queries filter `deleted_at: null`. Mongo's `_id` stays internal: business objects also carry a string `customer_id` or `form_id` so references survive export and RPA. Money is a whole-kyat integer. Indexes are declared in `backend/app/core/schema.py` and applied by `scripts/init-db.py`, so any machine rebuilds the same database; listing indexes lead with the field the dashboard filters on and end with `created_at`, and one index per owner (`created_by` / `owner_id`) serves the D11 "own records only" scope. `processing_status` holds one document per (form, stage); `extracted_data` is unique per (form, attempt) so re-runs are recorded, not overwritten. | 2026-12-15 |
| D32 | **Field-level encryption of customer data is delivered in Phase 3, before any real customer data exists.** §4.3 requires sensitive data to be encrypted; transport is already TLS (`mongodb+srv`). Application-level encryption of `nrc_number`, `phone_number` and `address` — with the key read from the environment, never the repository — is part of Phase 3, and no production customer record is stored until it is in place. Documents written before that point are evaluation data only (D26). | 2026-12-15 |
| D33 | **Authentication and authorization shape (Phase 3).** Passwords are Argon2id hashes (`argon2-cffi`, at least 12 characters with letters and digits). Access tokens are HS256 JWTs valid for 60 minutes carrying `sub`, `role`, `ver`, `iat`, `exp`, `jti`; there is no refresh token until the Phase 4 UI needs one. Revocation is a version bump: `users.token_version` moves on logout and the whole account's earlier tokens stop validating, so no token blacklist is kept. A token also stops working when the account is deactivated, soft-deleted, or its role changes. Authorization is a pair of FastAPI dependencies (`get_current_user`, `require_admin`) and listing queries are filtered by `owner_scope`, which returns `{}` for an admin and `{created_by: <id>}` for a General User (D11) — filtering never happens after the fact in the browser. Failed logins are throttled in-process (5 per 15 minutes per email+IP) and every attempt, success or failure, is written to `audit_logs`; Phase 10 moves the counter to Redis. A wrong password and an unknown email return the same 401, and the unknown-email path still pays for one hash verification so timing does not reveal registered addresses. | 2026-12-15 |
| D34 | **PII encryption rollout (refines D32).** The AES-256-GCM helpers and key handling are in place from Phase 3 (`app/core/crypto.py`, key in `OPENFLOW_FIELD_ENCRYPTION_KEY`, field name bound as additional authenticated data). The customer write path — Phase 5 for the uploaded form, Phase 8 for the approved record — must encrypt `nrc_number`, `phone_number` and `address` before insert and decrypt on read. Encrypted fields are not indexed for lookup; records are found by `customer_id`. No production customer record is stored before that path exists. | 2026-12-15 |
| D35 | **The dashboard is one endpoint with two shapes, and masking happens in the backend (Phase 4).** `GET /api/dashboard/summary` returns the same document to everyone, but an administrator receives organisation-wide counts plus the account totals while a General User receives counts restricted to rows they created and no account block at all — the split is decided from `users.role` on the server, never by hiding elements in the browser (D11, D22). Counting happens in MongoDB (one count per status plus one grouping per branch), so the response stays constant-sized at the 300 forms/day target. Customer lists mask `full_name`, `nrc_number`, `phone_number` and `address` for every row the viewer did not create, and flag each row with `masked: true` so the UI never presents a masked value as real. Opening one record reveals it, because only its creator or an administrator can reach it. Masking is applied after decryption, so ciphertext is never sent to the browser. | 2026-12-16 |
| D36 | **Account management rules (Phase 4, §4.2).** There is still no public registration; accounts are created by an administrator or by `scripts/create-admin.py`. A General User must always have a branch, because an uploaded form takes its branch from the uploader's profile (D13). An administrator cannot demote, deactivate or delete their own account, and the last administrator cannot be removed, so the system can never end up with nobody able to manage accounts. Every change (create, update, password reset, close) bumps `users.token_version`, so the affected account's existing sessions stop working immediately (D33). Closing an account is a soft delete; the document and its audit trail stay. | 2026-12-16 |
| D37 | **The audit trail has a read view, not a write API (§4.2, §8).** `GET /api/audit` is administrator-only and supports filtering by action, actor and entity plus paging; it never edits or deletes an entry. Entries continue to be written by the code that performs the action, and the collection stays append-only. | 2026-12-16 |
| D38 | **Form upload, storage and file management (Phase 5).** `POST /api/forms` takes the image as the raw request body with the display name in `?filename=`; the §7 stack does not include `python-multipart`, and one image per request needs no multipart envelope. Only images are accepted (PNG, JPEG, TIFF, WebP), identified by magic bytes rather than the declared name or browser type, capped at 25 MB. All access goes through `app/core/storage.py`: local disk (`OPENFLOW_STORAGE_LOCAL_DIR`, default `backend/var/forms`, git-ignored) is the default so development needs no MinIO, and `OPENFLOW_STORAGE_BACKEND=s3` points the same interface at MinIO or any S3-compatible endpoint (§7) with credentials from `.env` only (`boto3` is an optional `storage` extra). Objects are content-addressed (`forms/<owner_id>/<sha256>.<ext>`). An identical live image uploaded twice by the same owner returns the first row (`duplicate: true`, HTTP 200) instead of a second copy, backed by the partial unique index `uq_owner_sha256` that ignores soft-deleted rows. The branch is the uploader's (D13). Receipt records the `upload` stage in `processing_status` (§5 step 2). Listing and detail are scoped like every other collection (D11, D35), `GET /api/forms/{form_id}/file` streams the original scan to its owner or an administrator for the D14 detail view, delete is a soft delete that keeps the blob (§4.3), and upload and delete are audited. | 2026-12-16 |
| D39 | **Structured extraction engine, provisional template and Phase 1.5 harness (Phase 6).** The engine lives in `ai-engine/pipeline/` and is local-only: it reads an image and returns values, per-field confidence, warnings, evidence, canonical field boxes and timings; it never writes MongoDB and never calls RPA. The single form template (D27) is defined once in `ai-engine/models/template_v1.json` (version `v1-provisional`, canonical 1000×1414 with the printed page frame and inner boxes for each machine-read cell), because no scan of the bank's printed form exists in the repository yet; calibrating to the real form ships a new template JSON/version. Preprocessing decodes PNG/JPEG/TIFF/WebP (EXIF orientation, 50 MP cap), locates the printed page frame with OpenCV contours and warps it to the canonical page with a perspective transform; a lower-confidence ink-bbox/full-frame fallback warns `page_frame_not_detected`. Digits are segmented by illumination flattening, Otsu threshold, component filtering (border/grid-line removal) and MNIST-style normalisation, then read by a small local 784–96–10 MLP artifact (`digit_mlp_v1.npz`, 285 KB); the artifact was trained offline from MNIST plus synthetic system-font glyphs (public/synthetic data only; no customer or corpus forms, no training in deployment), and runtime uses NumPy inference only. Checkboxes are read by ink density inside the inner box (threshold 0.03) with an ambiguous-both-marked warning. The output keeps the eight D10 field keys: `full_name`, `address`, `branch` stay `None` (human/uploader, D13/D18); `nrc_number` stays `None` while its digit groups are returned separately as `nrc_digits.township`/`nrc_digits.serial` for the user to complete with letters (D18, §6.2); `date_of_birth` is ISO only when the 8 digits form a real date, `phone_number` and `initial_deposit` are digit/int values with range warnings; `account_type` is the fixed vocabulary Savings/Current. Per-field confidence multiplies alignment confidence by recognition confidence (0–1; `None` for machine-not-read fields). Because D30's Python 3.11 switch is only needed if the extraction stack requires it, and OpenCV/NumPy/Pillow run on the installed Python 3.14.8, the environment stays on 3.14.8. `pipeline/evaluate.py` reads a JSONL manifest of reviewer labels and reports raw per-field accuracy separately for field-box detection, digit fields (date of birth, phone, initial deposit, NRC digit groups) and account type (checkbox/vocabulary), with no threshold applied (D28). Until the real printed form scan and 200-form corpus (D20) are supplied and measured, the template stays provisional and no accuracy threshold is recorded. **Extended by D48 (2026-12-18):** the supplied blank M CB pages make `v2-mcb-2026` the default and the engine emits all 45 keys; the 200-form corpus measurement and accuracy threshold remain pending. | 2026-12-16 |
| D40 | **Extraction orchestration, validation and drafts (Phase 7, §5 steps 3–7).** The backend calls the Phase 6 engine through `app/services/engine.py`: it reads the stored scan, invokes `pipeline.extract.extract_form` in a worker thread, and never lets the engine touch MongoDB or RPA. The two endpoints are synchronous and owner/admin scoped: `POST /api/forms/{form_id}/extract` runs extraction and appends one attempt, returning HTTP 201 with the draft; `GET /api/forms/{form_id}/extraction` returns the latest non-deleted draft or 404 (`Form not found` / `No extraction yet for this form`). Synchronous execution is chosen because the §7 stack does not include Celery or Redis; a durable queue can replace the call site without changing the contract. The engine directory defaults to `ai-engine/` in the repo and can be overridden with `OPENFLOW_AI_ENGINE_DIR`. `processing_status` records `preprocess`, `extract` and `validate` stages; on failure the affected stages become `failed` and prior attempts stay untouched. Python validation (step 6) checks the engine result against the D10 eight-field contract and cross-field rules: human-owned fields (`full_name`, `address`, and the alphabetic part of `nrc_number`) are reported as warnings until entered at verification, machine values are kept even when semantically invalid, blank human fields count as missing with an error, and `branch` is always assembled from the source form row (uploader profile, D13) with mismatch flagged. A draft's `validation.passed` is true only when all eight fields are present, valid and no error issue remains. `extracted_data` stores the draft fields, confidence, NRC digit groups, warnings, validation report, image/box metadata, timings and attempt number; `nrc_number`, `phone_number`, `address` and the NRC digit groups are encrypted with the field-bound cipher (D32/D34), while engine `evidence` (which contains raw digits/PII) is never stored or audited. An extraction failure maps to stable HTTP errors: decode/input 422, engine unavailable 503, contract or persistence failure 500, scope/unknown form 404. Every extraction attempt writes an `extract` audit entry with non-PII detail (`result`, `attempt`, template/engine versions, validation outcome or error type). Drafts never approve a customer or trigger RPA; human verification is Phase 8. The Uploads preview auto-loads the latest draft and shows the scan beside read-only fields, issues and confidence (D14), with an Extract fields/Re-run button; new uploads trigger extraction automatically. **Extended by D48 (2026-12-18):** validation covers the 45-field contract, requires `full_name`, `nrc_number`, `phone_number`, `address`, `date_of_birth` and `account_type` for `passed`, treats `initial_deposit` and the 37 extended fields as optional, and encrypts the expanded PII set. | 2026-12-16 |

| D41 | **Human verification and approval (Phase 8, §5 steps 8-9).** `POST /api/forms/{form_id}/verification` takes the uploader's decision (`approve` with all eight validated D10 fields, or `reject` with an optional note) and returns HTTP 200 with the updated form, the verification log and, on approval, the new customer record. Only the uploader may decide: another General User gets 404 and an administrator who is not the uploader gets 403, because the user — not the admin — verifies customer records (D12). The branch is re-checked against the uploader's profile (D13). Approval validates through `CustomerFields`, compares the final values field by field with the latest decrypted extraction attempt, inserts the encrypted `customers` record (`nrc_number`, `phone_number`, `address` with the field-bound cipher, D32/D34), moves `bank_forms.status` from `draft` to `approved` under a conditional update, appends a `verification_logs` entry (`action: approve`, changes) and marks the `verify`/`save` stages done. Rejection moves the form to `rejected`, appends a rejection log and writes no customer; RPA is never triggered. Sensitive `verification_logs` change values are encrypted too. The partial unique index `uq_form_id` on live customers guarantees one customer per form; a repeat or concurrent decision returns 409, and a failed persistence step is rolled back before returning 500. Extraction is refused with 409 once a form is approved or rejected. Every success writes `approve` or `reject` to `audit_logs` with non-PII detail (customer ID, changed field names, attempt, note presence); in-route failures write a failed `verify`. The Uploads preview is the step-8 screen (D14/D16): the scan sits beside an editable eight-field form pre-filled from the latest draft, with per-field confidence, the issue list and a read-only branch; the uploader can Approve and save or Reject. **Extended by D48 (2026-12-18):** approval validates the 45-field contract with optional extended/deposit fields allowed blank, and the preview shows grouped 45-field sections with fixed-vocabulary selects. | 2026-12-17 |
| D42 | **RPA banking-software integration (Phase 9, §5 step 10).** Approval never triggers RPA. An administrator runs `POST /api/rpa/sync` (audited as `rpa`, counts only), which queues live `approved` records without a log and failed attempts whose exponential backoff is due; it never calls the portal. The separate worker (`rpa/worker.py`, Playwright lazily imported) claims one queued attempt atomically, re-checks live approval with `get_approved_for_rpa` before any portal call, and writes outcome + `rpa` audit. Retry policy: `OPENFLOW_RPA_MAX_ATTEMPTS=3`, `OPENFLOW_RPA_RETRY_BACKOFF_SECONDS=300`, attempt `n` waits `backoff * 2**(n-1)`; retries append a new attempt row (`uq_customer_attempt`), stale `running` claims are recoverable and retryable. Portal URL/selectors live in git-ignored `rpa/selectors.json` (example committed); credentials only in worker env/secret store (`OPENFLOW_RPA_USERNAME`/`OPENFLOW_RPA_PASSWORD`); failure messages contain only exception class names. `GET /api/rpa/logs` and `/api/rpa/summary` are owner-scoped for users and full for admins; `/rpa` page shows attempts and admin sync button. Live portal verification pends real selectors/URL/workflow/sandbox credentials. | 2026-12-17 |
| D43 | **Reporting and exports (Phase 10, §3).** All five reports (Daily Processing, Monthly Processing, User Activity, Extraction Accuracy, RPA Success and Failure) are administrator-only at `GET /api/reports/{kind}` with `GET /api/reports/{kind}/export?format=xlsx|pdf`, periods selected in `Asia/Yangon` (367-day cap on ranges), and invalid parameters mapped to 422. Builders use PII-minimised projections only; account labels are read only for User Activity. Extraction Accuracy is a production proxy from human corrections on the machine-capable fields of the real M CB template (14 fields, D48; not the D28 corpus threshold, which stays unset). Exports are pure-stdlib XLSX (multi-sheet, Unicode preserved) and PDF 1.4/Helvetica (Latin-1 only, non-Latin glyphs become `?`); every export is audited as `export` with kind/format/period/result and returned as an attachment with `Cache-Control: no-store`. Reports page shows type tabs, period controls, metric cards, section tables/totals/notes and both export buttons. | 2026-12-17 |
| D44 | **Security hardening and deployment topology (Phase 10).** The failed-login throttle is shared across workers through an optional Redis sorted set (`redis` extra), with SHA-256 key hashing (no email in Redis), 0.5 s timeout, 30 s failure cooldown and the in-process store always kept as fail-safe; when Redis is missing/down, login still works and is throttled per worker. A pure-ASGI middleware adds nosniff, DENY framing, no-referrer, restrictive Permissions-Policy, COOP/CORP and a same-origin CSP (plus HSTS only when `OPENFLOW_ENVIRONMENT=production`). Ubuntu deployment is Docker Compose (`infra/docker-compose.prod.yml`): Nginx gateway serving the React build over TLS 1.2/1.3 on 80/443 and proxying `/api`/`/health` (overwriting `X-Forwarded-For`, 30 MB body cap), backend image (context repo root, `backend/` + `ai-engine/`, non-root, 2 workers, `storage`+`redis` extras), internal-only Redis and MinIO with `minio-init` bucket creation; Atlas stays external. Production env template `backend/.env.production.example`, infra env template, root `.dockerignore`, and deployment/security/RPA runbooks under `docs/runbooks/`; secrets never enter images or git. | 2026-12-17 |
| D45 | **Pre-production security audit hardening.** Strict CSP without `'unsafe-inline'` (no inline styles or remote fonts) and bearer token in `sessionStorage`; production startup fails fast on missing/placeholder secrets, production docs/OpenAPI are disabled, `/health/db` and extraction errors expose no internals; atomic per-email+per-IP login reservation (Redis Lua) and separate password-change throttle, bounded hashed local fail-safe, hashed audit email; `full_name`, `date_of_birth` and verification notes encrypted at rest (D32/D34 extended, idempotent `scripts/reencrypt-pii.py`), audit append-only reinforced by a read+insert DB role; bounded extraction concurrency and report rows; last-admin race reverted and explicit-null user PATCH rejected; RPA requires HTTPS (override only via `OPENFLOW_RPA_ALLOW_HTTP` for isolated tests) and rejects embedded URL credentials; production compose requires Redis password and MinIO SSE-S3 key, binds local services to loopback, pins the compose subnet and Uvicorn trusted proxy range, sets `no-new-privileges`, Nginx rate-limits login and serves headers via a static-only snippet. Full record: `docs/decisions/D45-security-hardening.md`. | 2026-12-17 |
| D46 | **Extraction precision and trust fail-safes.** Local engine hardening without changing `openflow-ai-0.6.0` or `v1-provisional` coordinates: border-sliver removal; hollow rectangular frame removal independent of edge contact but corner-checked so a large `0` survives; illumination-normalized page-frame detection (`RETR_LIST`, inner-frame preference by aspect-penalized area ranking, 90°-tolerant aspect); required template `reference_image` (canonical size) used for 4-shift normalized-thumbnail orientation matching (`page_orientation_suspect`/`page_orientation_unverified`); cell top-2 margin evidence and `digit_low_confidence:<field>` warnings (cell confidence < 0.80 or margin < 0.20); gap suppression for phone/deposit/NRC; all machine values, NRC groups and confidences withheld when the page frame/orientation warnings fire. Backend maps the three page warnings to form-level errors, maps `digit_low_confidence:*` to `low_confidence_read` warnings, and adds its own `< 0.75` field-confidence `low_confidence_read` warning. Draft/verification UI marks low-confidence fields in amber using CSS classes only (D45 CSP). Synthetic checks only; real bank form calibration and the D20/D28 corpus measurement remain pending. Full record: `docs/decisions/D46-extraction-precision.md`. | 2026-12-17 |
| D47 | **Quality gates, coverage and CI.** Repository-wide QA hardening after a QA audit: Ruff clean for backend, ai-engine, rpa and scripts; pytest coverage floor of 80% for backend (`app`), ai-engine (`pipeline`) and the RPA portal adapter (`bank_portal`), with pytest-cov in the backend dev extras; frontend Vitest unit tests for formatting and API-wrapper behaviour, strict TypeScript production build and mocked Playwright E2E; one cross-platform gate runner `scripts/qa.py` and GitHub Actions CI (Python 3.11 and Node 24 jobs) enforcing these gates plus a tracked-file guard against `.env`/key/selector/coverage/Playwright artifacts. Not covered: real-stack E2E (Atlas/Docker/Redis/MinIO/live RPA), a frontend coverage threshold, and the D20/D28 real-form corpus. Full record: `docs/decisions/D47-quality-gates.md`. | 2026-12-17 |
| D48 | **M CB real form field extension.** The supplied blank pages 01 and 04 of the bank's real M CB individual account-opening form expand the D10 contract from eight to 45 ordered fields (original eight first, then `form_date`, `currency`, `product_name`, `account_type_2`, `account_type_3`, `father_name`, `gender`, `marital_status`, `nationality`, `email`, `passport_number`, `passport_expiry_place`, `visa_expiry_date`, `education`, `permanent_address`, `occupation`, `sector`, `company_name`, `designation`, `source_of_income`, `estimated_annual_income`, `minor_name`, `minor_nrc`, `minor_date_of_birth`, `minor_relationship`, `nominee_name`, `nominee_account_number`, `nominee_nrc`, `nominee_mobile`, `nominee_address`, `nominee_relationship`, `introducer_name`, `introducer_nrc`, `introducer_account_number`, `introducer_2_name`, `introducer_2_nrc`, `introducer_2_account_number`). The real template (`ai-engine/models/template_mcb_v2.json`, version `v2-mcb-2026`, with blank reference image) becomes the default alongside the retained `v1-provisional` fixture; it has 43 template fields and omits branch and initial deposit. `AccountType` gains `Call`; fixed vocabularies are added for currency, gender, marital status, nationality, education, occupation, source of income and estimated annual income. The 14 machine-read fields are `date_of_birth`, `form_date`, `account_type`, `account_type_2`, `account_type_3`, `currency`, `gender`, `marital_status`, `nationality`, `education`, `occupation`, `source_of_income`, `estimated_annual_income` and `minor_date_of_birth`; `phone_number` and `initial_deposit` are machine-capable only for `v1-provisional`. The engine extracts generically by template field kind, emits all 45 keys plus field-scoped warnings and keeps D46 withholding/evidence. Backend parsing requires all 45 keys, rejects human-field confidence and non-provisional phone/deposit values, assembles branch from the uploader, requires `full_name`, `nrc_number`, `phone_number`, `address`, `date_of_birth` and `account_type` for `passed`, treats `initial_deposit` and the 37 extended fields as optional, and suppresses missing-NRC-digit warnings on the real template. PII encryption/masking, verification logs, re-encryption helpers, reports and the UI cover the extended shape; reports keep the machine-field accuracy proxy separate from D28. Real-form accuracy is **not** claimed: only blank pages were supplied; anonymised filled samples and pages 02–03 are still required. Full record: `docs/decisions/D48-mcb-form-extension.md`. | 2026-12-18 |
| D49 | **Local real-photo feature alignment fallback (refines D46).** Primary contour page-frame detection and 4-shift thumbnail orientation matching remain unchanged; when they emit an unreliable-page warning and the template reference image is available, `pipeline/preprocess.py` attempts a local OpenCV SIFT homography fallback (input capped to 1400 px for matching, ≤5000 features, ratio 0.75, 5 px RANSAC; requires ≥24 good matches, ≥40 inliers, ≥25% inlier ratio, invertible homography, convex projected page covering 0.15–3.0× image area with ≥50% page / ≥15% image overlap, and ≥0.25 reference thumbnail correlation). Success reports `image.page.method = "feature_homography"`, projected corners/area ratio and `orientation_correlation`, with `orientation_shift`/`orientation_margin` null; alignment confidence is clamped to 0.55–0.74, deliberately below the 0.75 low-confidence threshold, so every feature-derived field is flagged `low_confidence_read` and highlighted for mandatory human verification. Failure preserves the original D46 detection/warp/warning and value-withholding fail-safe. Output stays the same 45 D48 fields, D18 recognition boundary, evidence/field-warning handling and local-only/no-external-API rules; engine/template versions and backend schema unchanged. Synthetic photo fixtures cover perspective, rotation/crop, unrelated-image rejection and backend adapter parsing; two user-supplied real photos were smoke-tested only in temp outside the repo and deleted. **Real-form accuracy remains unmeasured (D20/D28 pending).** Full record: `docs/decisions/D49-real-photo-feature-alignment.md`. | 2026-12-18 |
| D50 | **Consent-gated local training pool.** `POST /api/forms?filename=...&training_consent=true|false` records explicit per-form opt-in (default false) on `bank_forms`/`FormRow`; the Uploads UI adds an unchecked consent checkbox and `DELETE /api/forms/{form_id}/training-consent` lets the owner withdraw and hard-delete that form's samples (admins get 403, other users 404). `training_samples` is the documented 11th collection and explicit hard-delete exception to D31 (consent withdrawal, admin erasure and retention expiry delete rows; default 180 days). Capture runs only after approval of a consented form, best-effort (never blocks approval; rejections never capture): local engine crops configured boxes for D51 handwriting fields, checkbox selections and single-digit provisional fields; labels/crops are encrypted with AES-256-GCM binary `encb:v1:` ciphertext bound to `training.label.<field>`/`training.crop.<field>`, size/count capped and duplicates skipped. Administrator-only `/api/training` stats/list/review/purge/erase/export routes review `pending -> approved|rejected`; only approved non-expired samples export as a ZIP manifest+crops with `Cache-Control: no-store`. Audit actions add non-PII `training`/`model` values; labels, crops and PII never enter audit details or list responses. The pool is strictly separate from the D17/D20/D26 evaluation corpus, which is never used for training; no real samples are committed. Full record: `docs/decisions/D50-consent-training-pool.md`. | 2026-12-18 |
| D51 | **Local Burmese handwriting suggestions and model registry (amends D18).** Selected manual text fields (15: `full_name`, `address`, `father_name`, `product_name`, `permanent_address`, `sector`, `company_name`, `designation`, `minor_name`, `minor_relationship`, `nominee_name`, `nominee_address`, `nominee_relationship`, `introducer_name`, `introducer_2_name`) may receive local Burmese handwriting suggestions; NRC, phone, e-mail, numbers and digit/checkbox fields remain excluded. The engine compares each selected field ROI with the blank template reference to isolate added ink, runs a NumPy-only recognizer (line height 32, sliding 16x32 windows stride 8, MLP + greedy collapse decode, `handwriting_line_v1.npz`) and emits value/confidence only with `handwriting_suggested:<field>`; backend validation accepts manual values only with that warning for listed fields, emits `handwriting_suggested` + `human_verification_required`, and keeps the existing `< 0.75` `low_confidence_read` rule. Human verification stays mandatory; no auto-approval. Engine version is `openflow-ai-0.7.0`. `models/registry.json` and `pipeline/model_registry.py` track active/candidate/shadow/archived models by kind with SHA-256 integrity and offline `list|verify|register|approve|rollback` CLI; digit, checkbox calibration (`checkbox_calibration_v1.json`, D46 defaults) and handwriting active paths resolve through the registry. Offline tools retrain digits from approved D50 exports with a frozen form-grouped holdout and calibrate checkbox thresholds; training never runs at runtime and never uses the D20 corpus. The shipped handwriting model is bootstrapped from synthetic Myanmar fonts (Pillow `raqm=False`) and may be fine-tuned from approved pool exports: **real handwriting accuracy is not claimed** until labelled production samples are measured; D28 remains unset and real-form corpus measurement pending. Full record: `docs/decisions/D51-local-handwriting-suggestions.md`. | 2026-12-18 |
| D52 | **Bank-authorised Gemini vision assist (amends D6, D18 and A8).** The product owner confirmed the bank authorised Gemini and chose it as the primary engine; it is enabled only with `OPENFLOW_GEMINI_ENABLED=true`, `OPENFLOW_GEMINI_API_KEY` and `OPENFLOW_GEMINI_MODEL` from the environment/secret store (never repo/frontend/logs). Only per-field crops of the locally aligned canonical template page are sent (PNG inline images; never the whole scan or raw upload), limited to machine-capable fields, NRC digit groups when defined and the D51 manual text fields; manual fields outside D51 are neither sent nor accepted. Unreliable page alignment sends nothing and uses the local fail-safe. The 45-key contract is unchanged: invalid/unknown model items are dropped, confidence is Gemini score x local alignment confidence, every handwriting value keeps `handwriting_suggested:<field>` plus `human_verification_required`, values below 0.75 stay low-confidence flagged, and nothing is auto-approved. `engine_version` gains `+gemini` and `image.page.method` is `gemini_field_crops`. Any Gemini failure falls back to the local engine (marked `gemini_fallback_local` / `fallback_from: gemini`) unless fallback is disabled (then 503). Production startup validates the key, model and https base when enabled. **Accuracy is unmeasured:** mocked tests only; a D20-corpus comparison is required before any claim, and bank contracts/retention/consent terms stay outside the repo. Full record: `docs/decisions/D52-gemini-vision-assist.md`. **Extended by D53 (2026-12-22)** for the bank-authorised Roboflow EasyOCR workflow. **Rescinded by D54 (2026-12-23).** | 2026-12-21 |
| D53 | **Bank-authorised Roboflow EasyOCR workflow (extends D52).** A second cloud provider is authorised by the product owner after the bank confirmation: `OPENFLOW_ROBOFLOW_ENABLED=true` plus key, workspace and workflow ID from the environment/secret store; only one of Gemini/Roboflow may be enabled (production validation rejects both). It keeps D52's data minimisation (only per-field crops of the locally aligned canonical page, base64 PNG inputs; never the whole scan; unreliable alignment sends nothing) and local fallback. Because EasyOCR reads text and not marks, checkbox groups are neither sent nor accepted; digit/date/NRC/handwriting crops are normalised from raw OCR text and then checked by the same 45-key contract, with invalid values dropped. Handwriting still adds `handwriting_suggested:<field>` plus `human_verification_required`; nothing is auto-approved. Metadata is `image.page.method = roboflow_field_crops`, provider `roboflow`, `engine_version` ends `+roboflow`. The API key stays in the `Authorization: Bearer` header only (never URL/log/error/repo/frontend). The live workflow response schema and Burmese handwriting accuracy are **unverified** (mocked tests only); a D20-corpus comparison is required before any claim, and bank contracts/retention terms stay outside the repo. Full record: `docs/decisions/D53-roboflow-easyocr.md`. | 2026-12-22 | **Rescinded by D54 (2026-12-23).** | 2026-12-22 |
| D54 | **Cloud AI assists rescinded; local-only AI restored.** The product owner asked to remove the Gemini and Roboflow cloud AI designs, so D52 and D53 are rescinded: adapters, configuration, tests, env templates and runbook instructions are deleted and the backend uses `LocalExtractionEngine` only. D6/D18/A8 stand as written (with D51's local handwriting-suggestion amendment only); no field image, crop or PII goes to an external AI provider. Offline training (e.g. Colab, `ai-engine/training/`) remains allowed, but any resulting model must run locally and pass the D50/D51 registry and D28 evaluation before use. The D52/D53 records and rows stay for history, marked rescinded; the Vercel/Render hosting configuration is not affected. Full record: `docs/decisions/D54-rescind-cloud-assists.md`. | 2026-12-23 |
| D55 | **Multi-page form uploads (one record, several scans).** The product owner wants the real M CB pages to belong to one form record: `bank_forms` keeps the primary page (page 01) in its existing top-level fields and stores additional pages in an embedded `pages` array (reference fields + created_at), so no collection/index changes are needed and soft delete keeps every blob. `POST /api/forms/{form_id}/pages?filename=...` takes the raw image body (same sniffing/25 MB cap as D38), is uploader-only (other user 404, admin 403), requires a `draft` form, caps a form at 4 pages and rejects duplicate bytes within the form; each append is audited as `upload` with `operation: append_page` and non-PII detail only. `GET /api/forms/{form_id}/pages/{page_index}/file` streams any page with owner/admin scope and `no-store`; the existing `/file` route stays page 0. Extraction remains on the primary page only: page 04 has no calibrated template and pages 02-03 are missing, so extra pages are human reference. The upload UI accepts multiple images (first = primary, rest appended) and the preview shows page tabs plus an owner-only Add page action for drafts. Page 04 fields (signatures, photos, staff fields) are not in the 45-field contract. Full record: `docs/decisions/D55-multi-page-forms.md`. | 2026-12-23 |
| D56 | **Camera-only scan intake in the browser UI (refines D38/D55).** The Uploads page removes the file picker and drag-and-drop and captures scans directly with `getUserMedia` (rear camera preferred): a modal previews the stream, captures one or more PNG pages in memory, allows retaking the last page, and uploads only on confirmation. The first page is primary and further captures append to the same form (D55); the preview can reopen the camera with Add page while the form is a draft. The backend endpoints are unchanged (raw image bytes, 25 MB cap, sniffing), so a future local scanner bridge can still post. Camera access needs HTTPS/localhost and permission; denial shows an error and uploads nothing. Browsers cannot operate USB/TWAIN/WIA or network scanners - that would need a separate local bridge application, not yet built. Captured frames are never written to browser storage and the camera stream stops when the modal closes. Real hardware is not covered by automated tests (E2E uses a synthetic canvas stream). Full record: `docs/decisions/D56-camera-scan-intake.md`. | 2026-12-23 |

### Current repository layout (after D4/D5)

```
D:\New\Bank
├── ARCHITECTURE.md      <- this specification (authoritative)
├── ui-reference/        <- D2 visual sample only, not the app
│   ├── app.py           (Flask — kept only so the sample still renders)
│   ├── config.py        (imported by app.py, so it stays inside the bundle)
│   ├── requirements.txt
│   ├── templates/index.html
│   └── static/style.css, static/app.js
├── .idea/               (PyCharm settings — repointed in Phase 1, D25)
├── .venv/  venv/        (both broken — deleted and recreated with Python 3.11 in Phase 1, D25)
```

The current contents are the interim state: specification plus the visual sample and dead
environments. They are not the target tree.

### Target repository tree (D19, approved 2026-12-07)

```
D:\New\Bank
├── ARCHITECTURE.md      <- this specification (authoritative)
├── docs/                <- decisions, diagrams, runbooks
├── frontend/            <- React + TypeScript
├── backend/             <- FastAPI
│   ├── app/
│   │   ├── api/         routes and schemas
│   │   ├── core/        config, security, permissions
│   │   ├── models/      MongoDB documents
│   │   ├── services/    business logic
│   │   └── workers/     Celery tasks
│   └── tests/
├── ai-engine/           <- OpenCV field detection + digit/checkbox recognition
│   ├── pipeline/        preprocessing, layout, recognition
│   ├── models/          small local models / rules
│   └── tests/
├── rpa/                 <- Playwright workers
├── infra/               <- Docker, Nginx, compose, env templates
├── ui-reference/        <- D2 visual sample (read-only, not imported)
└── scripts/             <- dev/ops helpers
```

This is the Phase 1 build target and was created on 2026-12-14 (D29). The `ui-reference/`
sample stays quarantined and is never imported by target code.


---

## 1. Reserved

No content was dictated for section 1; the number is kept so existing references stay valid (D23).

## 2. Reserved

No content was dictated for section 2; the number is kept so existing references stay valid (D23).

## 3. Reports and Export

The system provides:

- Daily Processing Report
- Monthly Processing Report
- User Activity Report
- Extraction Accuracy Report
- RPA Success and Failure Report
- Export to Excel
- Export to PDF

---

## 4. User Permissions

The system must support multiple users, with two account classes — administrator and user
(D9). The Administrator section below was deleted by D7 on 2026-11-27 and **restored the same
day by D9**; the items marked *new* were added with the restoration. The account class is stored
as `users.role` (`admin` / `user`) — D22.

### 4.1 General User

- View their own registered records only (D11). Other users' records are not visible to a
  General User.
- View their own processing summaries — counts and status of the records they submitted
  (D11).
- View their own record details.
- Edit only their own records (D11).
- Cannot edit other users' records.
- Cannot delete other users' records.
- Cannot create or manage accounts; the admin does that (D12).

### 4.2 Administrator

- Manage users. *(covers creating system user accounts — D12)*
- Assign `users.role` (`admin` / `user`, D22). The `roles` permission bundles are reserved for
  future use; no permission list is defined yet.
- View system-wide statistics.
- Monitor processing activities.
- Review audit logs.
- **Open system user accounts — admin only** *(new, D9; scope fixed by D12)*.
- **View every user's entries in full detail in the admin dashboard** *(new, D9)*.

#### 4.2.1 Admin dashboard detail requirement

"User စာရင်းသွင်းတာတွေကို admin dashboard မှာ အားလုံး အသေးစိတ်ပြချင်တယ်" — the admin sees
**all** records registered by **all** users, **in detail**, not as aggregate counts. Two
consequences, both now settled:

- The field list is settled by D10, extended by D48 — the detail view shows the 45 M CB
  fields of §6.1 plus the original scanned page next to them (D14).
- D14 settles the layout question: **one record-detail layout** (values beside the scanned page)
  serves both the admin's per-record view and the user's §5 step-8 verification screen. D12 fixes
  that the **user**, not the admin, performs verification and correction. Under D55 the detail view can switch between the attached pages of the same form; page 01 remains the extraction input.

### 4.3 Data Privacy

- Mask sensitive customer information when viewed by unauthorized users.
- Enforce permissions on the backend.
- Maintain audit logs for important actions.
- Use soft deletion or archival rather than permanent deletion.
- Encrypt sensitive customer data.
- **D50 exception to D31:** `training_samples` is the explicitly documented hard-delete collection: owner consent withdrawal, administrator erasure and retention expiry delete rows instead of setting `deleted_at`; labels/crop bytes are encrypted with type/field-bound AAD and are excluded from audit details and list responses. The pool is separate from the D17/D20/D26 evaluation corpus and requires explicit per-form consent before capture.
- **D54 note:** the D52/D53 cloud AI assists were rescinded; no form crop is sent to an external AI provider. Extraction runs on the local engine only, and training-derived models must be deployed locally.
- **D11 note:** because a General User sees only their own records, the masking rule now applies
  to any surface where a non-owner can see a record (e.g. admin support views). The earlier
  §4.1 "view all users' records" clause is superseded and Q4 is closed.



---

## 5. Local AI Architecture

The AI processing must run locally without calling external AI APIs.

> **D54 note (2026-12-23):** the D52/D53 cloud assists (Gemini, Roboflow) were rescinded and removed. AI processing is local-only again, as this section requires. Offline training in a GPU environment is allowed only when the resulting models run locally inside the deployment.

### Processing workflow

| # | Step | Actor |
|---|------|-------|
| 1 | User scans a handwritten bank form with the camera (one or more pages; page 01 is primary, D55/D56) | Frontend |
| 2 | FastAPI receives the uploaded file | Backend |
| 3 | OpenCV preprocesses the image and locates the field boxes of the single form template (D27) | Local AI engine |
| 4 | Digits, checkboxes and fixed-vocabulary values are recognised; selected manual fields may get a local Burmese handwriting suggestion for human review (D18 amended by D51) | Local AI engine |
| 5 | Values are assembled per field; full name, address and other free text are entered or corrected by the user, optionally pre-filled from a D51 suggestion | Local AI engine / Frontend |
| 6 | Python validation checks extracted fields | Backend |
| 7 | Confidence scores are calculated (field detection + recognition) | Local AI engine |
| 8 | User verifies and corrects the extracted data | Frontend (human) |
| 9 | Approved information is saved to MongoDB Atlas | Backend |
| 10 | RPA processes approved information | RPA worker |

> **Note (D18 as amended by D51):** a compact local Burmese handwriting recognizer may suggest values for 15 selected manual text fields, always flagged `handwriting_suggested:<field>` and requiring mandatory human verification. NRC, phone, e-mail, number fields and all digit/checkbox fields remain machine-only under D18. No external cloud AI API is used by default; the optional bank-authorised Gemini assist (D52) sends field crops only and never uses the D17/D20 evaluation corpus for training. Real handwriting accuracy is not claimed until labelled production samples are measured.

### Form template and evaluation gate (D27, D28)

**One form template (D27).** All four branches use the same printed account-opening form and the
same field-box layout. `branch` is a data value taken from the uploader's profile (D13), not a
separate form. OpenCV therefore defines the field boxes once; a new template version is needed
only if the bank changes the printed form, and it is versioned together with its field-box
definition.

**Accuracy is gated by measurement (D28).** No numeric threshold is fixed yet — the owner does
not have a figure to dictate. Phase 1.5 runs the pipeline over the 200-form corpus (D20) and
reports per-field accuracy separately: field-box detection, every template digit/date
field and checkbox/vocabulary group (D48). The acceptance threshold is set from the
measured baseline and the branch's tolerance for manual correction; until it is recorded here, the
evaluation reports raw per-field accuracy rather than pass/fail.

---

## 6. Database Collections

MongoDB Atlas is used with the following collections:

| # | Collection | Purpose (from this specification) |
|---|------------|-----------------------------------|
| 1 | `users` | system user accounts (§4) |
| 2 | `roles` | permission bundles assigned to accounts; managed by the admin (§4.2). Kept for future use — the admin/user class itself is `users.role` (D22). |
| 3 | `customers` | approved customer records (§5 step 9) |
| 4 | `bank_forms` | uploaded form images/references (�5 step 1); one row per form with extra pages embedded (D55) |
| 5 | `extracted_data` | recognised field values + per-field confidence (§5 steps 5–7); free-text fields hold the user's entry (D18) |
| 6 | `verification_logs` | human verification and correction events (§5 step 8) |
| 7 | `processing_status` | per-job pipeline state (§5 steps 2–10) |
| 8 | `rpa_logs` | RPA execution results (§5 step 10, §3 RPA report) |
| 9 | `audit_logs` | important user actions (§4.3, §8); reviewed by the admin (§4.2) |
| 10 | `notifications` | system notices; the event list is still to be defined, so the bell stays deleted until it exists (D15) |
| 11 | `training_samples` | explicit-consent training samples (D50): encrypted labels/crops, moderation status, retention expiry; explicit hard-delete exception to D31 (not for the D20 evaluation corpus) |

Schema conventions — identifiers, timestamps, soft delete, index rules and the money/status
**D50 collection note:** `training_samples` is the explicitly documented hard-delete exception to D31 (consent withdrawal, admin erasure and retention expiry physically delete rows); all other collections keep soft deletion. Labels/crops are encrypted with field-bound AAD and audit details never contain them or PII.

types — are recorded in D31. The machine-readable definitions live in
`backend/app/core/schema.py` and are applied by `scripts/init-db.py`; this table remains the
authority for *what* each collection is for.

### 6.1 Authoritative `customers` / `extracted_data` fields (D10, extended by D48)

D10 fixed the original eight-field list; D48 extends it to the complete 45-field M CB form
contract. `customers` stores the verified values; `extracted_data` stores the same fields
with a per-field confidence score (§5 step 7). `bank_forms` keeps the source image that
produced them. "Source" reflects D18 as amended by D51 — only digits, checkboxes and a fixed vocabulary are machine-recognised by default; 15 selected free-text fields may receive a local handwriting suggestion that requires mandatory human verification (D51); all other free text is entered or corrected by the user.

The original eight fields remain first and unchanged in name:

| # | Field | Type / allowed values | Source |
|---|-------|----------------------|--------|
| 1 | `full_name` | text | entered/corrected by the user; local suggestion possible with warning (D18, D51) |
| 2 | `nrc_number` | text | on provisional: digit groups recognised + letters entered; on v2: entered/corrected by user (D18) |
| 3 | `date_of_birth` | date | digit recognition (D18) |
| 4 | `phone_number` | text | provisional: digit recognition; v2: entered/corrected by user |
| 5 | `address` | text | entered/corrected by the user; local suggestion possible with warning (D18, D51) |
| 6 | `branch` | Meiktila / Mandalay / Yangon / Naypyidaw | fixed to the uploading user's branch, not read from the form (D13) |
| 7 | `account_type` | Savings / Current / Call | checkbox / fixed-vocabulary recognition (D18, D48) |
| 8 | `initial_deposit` | number (MMK), optional | provisional: digit recognition; absent on v2 |

The 37 D48 extended fields, in contract order, are:
`form_date` (date, machine), `currency` (`MMK`/`FCY`, machine), `product_name` (text),
`account_type_2` / `account_type_3` (AccountType, machine), `father_name` (text),
`gender` (`Male`/`Female`, machine), `marital_status`
(`Single`/`Married`/`Other`, machine), `nationality` (`Myanmar`/`Other`, machine),
`email`, `passport_number`, `passport_expiry_place`, `visa_expiry_date` (text),
`education` (`Undergraduate`/`Graduate`/`Post Graduate`/`Other`, machine),
`permanent_address` (text), `occupation` (`Employed`/`Self-employed`/`Student`/
`Business Person`/`Retired`/`Government Service`/`Dependent/Housewife`/`Other`, machine),
`sector`, `company_name`, `designation` (text), `source_of_income` (`Salary`/`Commission`/
`Sale of Asset`/`Investment`/`Other`, machine), `estimated_annual_income` (`<1 Mil`/
`1-5 Mil`/`5-10 Mil`/`10-25 Mil`/`> 25 Mil`, machine), `minor_name`, `minor_nrc` (text),
`minor_date_of_birth` (date, machine), `minor_relationship` (text), `nominee_name`,
`nominee_account_number`, `nominee_nrc`, `nominee_mobile`, `nominee_address`,
`nominee_relationship` (text), `introducer_name`, `introducer_nrc`,
`introducer_account_number`, `introducer_2_name`, `introducer_2_nrc`,
`introducer_2_account_number` (text). All 37 are optional; machine values may be `null`
when not read. The exact machine-readable list, order, vocabularies and labels live in
`backend/app/models/fields.py` and the two AI templates. Under D51 the 15 selected manual text fields (`full_name`, `address`, `father_name`, `product_name`, `permanent_address`, `sector`, `company_name`, `designation`, `minor_name`, `minor_relationship`, `nominee_name`, `nominee_address`, `nominee_relationship`, `introducer_name`, `introducer_2_name`) may also carry a local handwriting suggestion and confidence, always with `handwriting_suggested:<field>` / `human_verification_required` warnings; the user must verify every suggestion and all other manual fields remain user-entered.

### 6.2 Field automation matrix (D18, extended by D48)

This is the per-field contract Phase 6 implements. It follows directly from D18's limit —
digits, checkboxes and a fixed vocabulary only. The field boxes come from the single form
template (D27); accuracy is judged by the measurement rule in §5 (D28).

| Field group | Machine step | Human step at §5 step 8 |
|-------------|--------------|--------------------------|
| `full_name`, `address`, names/IDs/contact/employment/nominee/introducer free text | selected 15 text fields: local handwriting suggestion with low-confidence flag (D51); all others none | type/verify or correct every suggestion |
| `nrc_number` | provisional: digit groups; v2: none | type/confirm and correct digits |
| `bank` digits (`date_of_birth`, `form_date`, `minor_date_of_birth`); `phone_number`/`initial_deposit` on provisional only | recognise digits | correct if misread |
| fixed-vocabulary checkboxes (account types, currency, gender, marital status, nationality, education, occupation, source of income, estimated annual income) | read checkbox / vocabulary | correct if needed |
| `branch` | taken from uploader profile (D13) | displayed read-only |

D51 amends D18 only for the selected 15 text fields: suggestions are local-only proposals flagged for mandatory human verification, and the D17/D20 evaluation corpus is never used for training. Real handwriting accuracy remains unmeasured.

---

## 7. System Architecture

| Layer | Technology |
|-------|------------|
| Frontend | React.js + TypeScript |
| Backend | Python + FastAPI |
| Database | MongoDB Atlas |
| Local AI Engine | Local OpenCV + NumPy digit/checkbox/vocabulary recognition, active model registry (SHA-256) and a compact local Burmese handwriting line recognizer for selected manual text fields with mandatory human verification (D18 amended by D51); no external cloud AI API (D54) |
| Task Processing | Celery + Redis |
| RPA | Python + Playwright |
| File Storage | MinIO / S3-compatible storage |
| Deployment | Docker + Nginx + Ubuntu Server |

### 7.1 UI baseline taken from the current sample (D2 visual reference, D8 build list)

The existing screen sample is a **style and layout target, not code to extend** (D2), and under
D8/D11 it is also the list of screens the system provides — the admin at full scope, the General
User permission-reduced. The React + TypeScript frontend reproduces these layouts, then is built
properly on §5/§7. What carries forward:

| Existing sample surface | Role in the target system | Disposition (D15) |
|-------------------------|---------------------------|-------------------|
| Sidebar: Dashboard / Applications / Customers / Settings / Logout | Primary navigation | Keep; the user sees a permission-reduced set |
| Topbar: breadcrumb, global search, notifications, profile | Workspace chrome | Search and profile stay; the notification bell and its red dot are deleted until a notification event list exists |
| Summary cards row (Customer List, Branches, Scan New Form CTA) | §3 dashboard KPI tiles | Keep; admin sees system-wide figures, the user sees their own |
| Branch Overview table with bars | per-branch processing view | Keep (admin) |
| Extraction Performance panel (Forms processed, Failed jobs, Avg. processing time) | §3 extraction accuracy/throughput report | Keep; the old "OCR" label becomes "Extraction" under D18 |
| Customer List table + search + branch filter + empty state | §4 record views | Keep; one row per record |
| Processing Workflow strip | §5 steps 1–10, kept as the system's own self-description | Keep as a non-interactive display (D15) |
| Applications page + status pills (Pending / In Review / Approved) | §5 step 8 verification queue | Keep the page; bind the pills to `processing_status`, no decorative states (D15) |
| Add-Customer modal (name, branch, account type) | §5 step 8 correction form — only a 3-field subset | Replace with the 45-field M CB verification screen (D10, D16, D48) |
| Toast notifications | §4.3 action feedback | Keep — action feedback, not a dead control |
| Design tokens: navy/blue palette, Inter, 10px radius, single shadow | §7 frontend style contract | Keep |

#### 7.1.1 Coverage check of the sample against §5 (required by D8)

Because D8 fixes the sample as the build list (D11: the sample is the admin dashboard), it was
walked against §5's ten processing steps. It covers the surroundings of the pipeline, not the
pipeline:

| §5 step | Present in the sample UI? |
|---------|---------------------------|
| 1 Upload handwritten form | ⚠️ button only (`Scan New Form`, `Upload Form`) — no picker, no drag-drop, no preview |
| 2 FastAPI receives file | backend, not a screen |
| 3 OpenCV preprocess | ❌ nothing |
| 4 Recognise digits/checkboxes/vocabulary (D18) | ❌ nothing |
| 5 Assemble extracted fields; free text entered by user (D18) | ❌ nothing |
| 6 Python validation | ❌ nothing |
| 7 Confidence scores calculated | ❌ **no element in the sample displays a confidence value** |
| 8 **User verifies and corrects** | ❌ **the screen this step needs does not exist.** The nearest thing is the Add New Customer modal (name, branch, account type) — no form image alongside it, no per-field confidence, no accept/reject action, and its three fields are only a subset of the customer fields fixed by D10 (§6.1; 45 under D48) |
| 9 Approved data saved to Atlas | ⚠️ implied by the customer table |
| 10 RPA processes approved records | ⚠️ Applications page status pills (Pending / In Review / Approved) carry no RPA outcome |

**Consequence:** D8 pins roughly half of §5. Steps 3–8 — the reason the system exists — have no
design in the sample to copy. **D16 resolves step 8:** D8 is lifted for that screen, so it is
designed from the §5 flow (scanned page, 45 fields under D48, per-field confidence, accept/reject). Steps
3–7 are backend stages, not screens.

#### 7.1.2 The "Admin" strings in the sample — resolved by D9 and D11

D7 deleted the administrator role and D8 said reproduce the sample, which put three visible
strings in conflict. D9 restored the admin tier, and D11 then made the sample the **admin**
dashboard at full scope. The wording is therefore legitimate as written, and the question is no
longer "whose screen is this":

| Location in `ui-reference/templates/index.html` | Text | Legitimate for |
|-------------------------------------------------|------|-----------------|
| Topbar profile | avatar `AD`, label `Admin` | admin |
| Settings field label | `Administrator name` | admin |
| Settings field value | `Admin` (readonly) | admin |
| Summary row | 286 forms processed, 8 failed, avg 24 sec, 4-branch overview | admin (system-wide) |

→ **Resolved by D11 (2026-12-07):** the sample is the **admin dashboard** at full scope. The
General User gets a permission-reduced version of the **same visual language** — own summary
figures and own records only — so no second design is needed.


### 7.2 Stack differences from the current sample (recorded, not yet acted on)

| Concern | Current sample | This specification |
|---------|----------------|--------------------|
| Backend framework | Flask | FastAPI |
| Frontend | Jinja template + Bootstrap + vanilla JS | React.js + TypeScript |
| Database | `config.py` declares MySQL (not the target); no SQLite file remains (removed by D4) | MongoDB Atlas |
| Job queue | none | Celery + Redis |
| File storage | local `uploads/` folder | MinIO / S3-compatible |
| Auth | none | users + roles (§4), backend-enforced |
| AI | none | local OpenCV + structured field extraction (§5, D18) |

### 7.3 Compute model under D6 (CPU-only, pip packages)

Recorded as analysis of his ruling, not a change to it.

**Throughput is not the binding constraint at the volumes this UI implies.** Using the
sample dashboard's own figures — 286 forms processed, 24 sec average:

```
286 forms x 24 s  = 6,864 CPU-seconds/day  ≈ 1.9 CPU-hours/day
One core available ≈ 24 CPU-hours/day      → roughly 8% utilisation
```

So a single ordinary CPU core, scheduled through Celery + Redis (§7), absorbs a full branch
day's forms with headroom to spare. **The GPU concern raised during the audit does not apply
to inference at this scale and is withdrawn.** It only returns if volume grows by an order of
magnitude or if measured per-form latency turns out far above 24 s.

**D21 sets the design target at 300 forms/day.** At the mock 24 s per form that is 7,200
CPU-seconds/day ≈ 2 CPU-hours/day — about 8% of one core — so the conclusion is unchanged. Under
D18 the real per-form cost should be lower than the mock figure.

Caveat on the 24 s figure: it is a number typed into the mock UI, not a measurement. Two
components behave very differently on CPU and must be measured, not assumed, in the Phase 1.5
spike:

| Stage | CPU behaviour to verify |
|-------|-------------------------|
| OpenCV preprocessing | cheap, milliseconds per page |
| PaddleOCR detection + recognition | one forward pass per region; typically seconds per page |
| TrOCR recognition | autoregressive **per line-crop** — a form with ~30 handwritten lines is ~30 decoder passes, which is where CPU time actually accumulates |

Under D18 the TrOCR row is no longer used; it is kept as analysis of the rejected option. The
remaining CPU cost is field detection plus digit/checkbox recognition, which is far cheaper.

### 7.4 Open risks created by D6

These are consequences of "pip packages, no dedicated hardware". R1 is verified, R2 is resolved by
D18 (structured extraction), R3 is closed by D26 and R4 is set by D21 (300 forms/day).

| # | Risk | Status |
|---|------|--------|
| R1 | **Myanmar-script model availability.** Installing the packages does not by itself buy Burmese literacy. | **VERIFIED 2026-11-27 — no off-the-shelf Burmese model exists.** See §7.4.1. Bypassed by D18: no model is trained. |
| R2 | **Training compute vs D6 — re-opened by the owner (2026-12-07).** An earlier draft anticipated fine-tuning an OCR model on a custom Myanmar dataset. Inference on CPU is fine; *training* on CPU is generally impractical. The owner ruled that the question **cannot be solved by CPU/GPU capacity alone**. See §7.4.2. | **Resolved by D18 — structured extraction; no training** |
| R3 | **Evaluation-sample privacy conflict.** The 200-form evaluation corpus (D20) is still real customer data (NRC numbers, addresses, phone, deposits). §4.3 masking/encryption/soft-deletion and §8 "form images must be protected" apply to it. | **Closed by D26 — anonymise, store separately, delete after evaluation** |
| R4 | **Volume target.** The design target is 300 forms/day (D21); CPU-only is adequate at that level. §3's Daily/Monthly Processing Report will confirm actual volume and show when more headroom is needed. | **Set by D21 — 300 forms/day** |

#### 7.4.1 Verification result for R1

Shell network is blocked on this machine (curl to github.com, raw.githubusercontent.com,
codeload and PyPI all returned `000`), so this was verified through a CDN mirror of the
upstream language document plus targeted searches.

**PaddleOCR PP-OCRv5 — the 106-language recognition list:**

| Southeast Asian script | In the official list? |
|------------------------|-----------------------|
| Thai | ✅ present |
| Vietnamese | ✅ present |
| Malay | ✅ present |
| Indonesian | ✅ present |
| Lao | ❌ absent |
| Khmer | ❌ absent |
| **Burmese / Myanmar** | ❌ **absent** |

Two conclusions follow, and they point in opposite directions:

1. **Good news — this is a data problem, not an engine problem.** PaddleOCR already ships a
   working non-Latin Southeast Asian script model (Thai). The architecture can be fine-tuned
   onto Myanmar script; nothing about the package forbids it. D6 ("pip packages only") is
   therefore compatible with a Burmese model **existing**, just not with one being *downloaded*.
2. **Bad news — the model must be made, not installed.** A Myanmar recognition model has to be
   trained on labelled Burmese samples, which puts §5's note ("may require a custom dataset and
   fine-tuning") on the critical path rather than as a contingency, and re-opens R2 (training
   compute) and R3 (training-data privacy).

Independent corroboration:

- **TrOCR has no Burmese checkpoint.** Community fine-tunes exist per-script — Cyrillic
  handwriting (`trocr-handwritten-cyrillic`, `trocr-large-handwritten-ru`) — which is the exact
  pattern a Burmese effort would have to repeat.
- TrOCR processes **one cropped text line at a time**, so a production pipeline additionally
  needs line segmentation — reinforcing §7.3's note that TrOCR is where CPU time accumulates.
- A Myanmar AI community thread reports trying PaddleOCR and simpleHTR on Burmese handwriting
  and getting only isolated-character recognition, not connected script.
- **Notable constraint tension:** Google Cloud Vision *does* list Myanmar (`my` / `Mymr`) among
  its supported languages. The one mainstream OCR service that handles Myanmar out of the box
  is precisely an external cloud AI API, which §8 forbids. Recorded as a consequence of the
  requirements, not as a proposal to change them.

**Superseded on 2026-12-07 by D18:** the pipeline no longer needs a Burmese handwriting model —
only digits, checkboxes and a small vocabulary are recognised, and free text is entered by the
user. R1's finding stays true, but model-building is off the critical path.

#### 7.4.2 R2 re-evaluation — no compute-only answer

On 2026-12-07 the owner ruled that R2 must not be answered by "buy CPU/GPU time": hardware alone
does not solve it. An alternative extraction method has to be chosen. **D18 selects path A.**
Paths B and C remain fallbacks if A proves insufficient; path D is excluded by the owner's ruling.

| Path | What it means | Trade-off |
|------|---------------|-----------|
| **A. Structured-form extraction — selected by D18** | OpenCV locates the field boxes of the single form template (D27); recognition is limited to digits, checkboxes and a small fixed vocabulary (branch, account type). Name/address are typed or corrected. | No Myanmar handwriting model needed; CPU-only. Scope shrinks from "read any handwriting" to "read the constrained fields". |
| **B. Existing Burmese engine + human verification** | Use an off-the-shelf engine with Burmese support (e.g. Tesseract's `mya` model — availability to be confirmed on the target machine) and let §5 step 8 correct the output. | No training. Handwriting accuracy is expected to be poor; the human does most of the work. |
| **C. Community / partner model** | Obtain a pre-trained Burmese handwriting model from a university or open-source community, with a licence review and an accuracy test. | No training compute, but availability, licence and quality are unverified; this machine's network is blocked, so it cannot be checked here. |
| **D. Fine-tune an existing model** | Transfer-learn from PaddleOCR Thai/Vietnamese or a Cyrillic TrOCR checkpoint on a small labelled set. | Best accuracy ceiling, but it is still training and therefore still needs the compute the owner has ruled out. |

A is selected, but Phase 1.5 still has to measure it on real form samples; if it falls short, B/C
are the fallbacks. Any path that keeps a "confidence score" (§5 step 7) must still produce one —
A can score field detection and digit recognition, B can use the engine's own confidence.

---

## 8. Important Requirements

- No external Cloud AI APIs.
- All OCR and AI inference must run locally.

> **D54 (2026-12-23):** the D52/D53 cloud assists were rescinded; all OCR and AI
> inference runs locally and no other cloud AI service is permitted.
- MongoDB Atlas is used as the cloud database.
- Customer form images and extracted information must be protected.
- Extracted data must be verified by an authorized human before RPA execution.
- RPA must process approved records only.
- All important user actions must be recorded in audit logs.
- The backend must enforce user permissions.
- The system must support multiple concurrent users.
- The architecture should support future AI model improvements.

---

## 9. Development Phases

| Phase | Scope |
|-------|-------|
| 1 | Project Setup and Architecture — target tree (D19) and scaffold created 2026-12-14 (D29). |
| 2 | MongoDB Atlas Connection and Database Design — connected 2026-12-15; ten collections and their indexes created in database `openflow` (D31). |
| 3 | User Authentication and Authorization — login, logout, token revocation, role enforcement and PII encryption helpers delivered 2026-12-15 (D33, D34). |
| 4 | Dashboard and User Management — backend delivered 2026-12-16: role-aware summary, customer list/detail/soft delete, account management and audit view (D35–D37). **Consistent again after D9**: user management belongs to the admin (§4.2). Admin dashboard specified by D11; the user dashboard is its permission-reduced variant. |
| 5 | Form Upload and File Management — backend and React page delivered 2026-12-16: raw-body image upload, local or S3/MinIO storage, per-owner dedupe, scoped list/detail/file/soft-delete endpoints, Uploads page with drop zone, preview and close (D38). |
| 6 | Image Preprocessing and Structured Field Extraction — engine delivered 2026-12-16 (D39): OpenCV page-frame alignment, provisional single template (D27), digit MLP, checkbox/vocabulary reading, per-field confidence and the Phase 1.5 manifest harness reporting raw accuracies (D28). Real printed form template calibration and the 200-form corpus measurement remain pending. |
| 7 | AI Field Extraction and Validation - backend and Uploads UI delivered 2026-12-16 (D40): synchronous owner/admin extraction endpoints, `preprocess`/`extract`/`validate` stage tracking, contract and cross-field validation, encrypted `extracted_data` attempts, non-PII audit, and scan-plus-draft preview with manual re-run. Human verification remains Phase 8. |
| 8 | Human Verification and Approval — backend and Uploads UI delivered 2026-12-17 (D41): owner-only approve/reject endpoint, encrypted `customers` creation, field-by-field `verification_logs`, `verify`/`save` stages, non-PII audit and editable scan-beside-fields verification screen. No RPA is triggered. |
| 9 | RPA Banking Software Integration - backend queue/log API, standalone Playwright worker and `/rpa` page delivered 2026-12-17 (D42): approved-only queueing with retries and exponential backoff, owner-scoped logs/summary, non-PII audit. Live portal verification remains pending the real URL, selectors, workflow and sandbox credentials. |
| 10 | Reporting, Security Testing and Deployment - delivered 2026-12-17 (D43, D44): five admin-only reports with audited Excel/PDF exports, Redis-shared login throttle with in-process fail-safe, security response headers, Docker/Nginx production stack and deployment, security and RPA runbooks. Live deployment and certificate issuance remain pending server/domain details. |

---

## 10. Final Goal

Build a secure, scalable, multi-user, web-based AI system that can automatically recognize
the structured fields of handwritten bank account opening forms (digits, checkboxes, fixed
vocabulary), extract customer information with human entry/correction for free text, allow
human verification, store approved records in MongoDB Atlas, and automate data entry into
authorized banking software.

The system must use open-source local AI packages and models without depending on paid
external Cloud AI APIs.

---

## Question log (all closed)

Decisions live in the binding table above. This section keeps the history: each item is marked
with the decision that closed it. (Resolved by D2/D3: keep the Flask sample or rewrite in place.
Resolved by D4/D5: the dead files and where the UI sample lives. Resolved by D10–D26: customer
fields, dashboards, account-opening scope, branch source, detail-view image, dead controls,
verification screen, dataset source and size, structured extraction, repo tree, volume target,
roles model, reserved sections, sample retention, environment cleanup and evaluation-data policy.)

**No owner-decisions remain open as of v2.1 (2026-12-14).** Implementation is underway in
Phase 1 (D29). The form template is settled by D27; the numeric accuracy threshold is
deliberately deferred to the Phase 1.5 measurement (D28).

1. ~~**Sections 1 and 2** of this specification were not dictated.~~ **Closed by D23
   (2026-12-07)** — both stay reserved and the numbering does not shift.
2. ~~**`branch` field source.**~~ **Closed by D13 (2026-12-07)** — branch is fixed to the
   uploading user's branch; it is not OCR'd from the form.
3. ~~**`customers` field list.**~~ **Closed by D10 (2026-12-07)** — the eight fields are
   authoritative: full name, NRC, date of birth, phone, address, branch, account type and
   initial deposit. See §6.1. Extended to 45 fields by D48 (2026-12-18).
4. ~~**§4.1 vs §4.3.**~~ **Closed by D11 (2026-12-07)** — a General User sees only their own
   records, so no masking question arises between users. §4.3 masking stays as defence in depth
   for any surface where a non-owner can see a record.
5. ~~**`ui-reference/app.py` and `config.py`.**~~ **Closed by D24 (2026-12-07)** — they stay
   until the React frontend exists, then are deleted with `ui-reference/`.
6. ~~**Target repository tree.**~~ **Closed by D19 (2026-12-07)** — monorepo split into
   `docs/`, `frontend/`, `backend/`, `ai-engine/`, `rpa/`, `infra/`, `ui-reference/` and
   `scripts/`. See the target tree above.
7. ~~**`.idea/`, `.venv/`, `venv/`.**~~ **Closed by D25 (2026-12-07)** — the broken
   virtualenvs are deleted and recreated with Python 3.11 in Phase 1; `.idea/` is repointed then.
8. ~~**A Myanmar model is now a required component, not a contingency (R1 verified).**~~ **Closed
   by D18 (2026-12-07)** — no Burmese handwriting model is trained. Phase 6 becomes structured
   field extraction (OpenCV + digits/checkboxes/vocabulary).
9. ~~**Dataset ownership and size.**~~ **Closed by D17 and D20 (2026-12-07)** — 200 anonymised
   real forms (50 per branch), two reviewers, 20% double-labelled. Used for evaluation/regression,
   not training (D18).

### Consequences of D7 (admin removed) — closed by D9

Kept as a record; each was answered by restoring the administrator tier.

10. ~~**Who creates user accounts?**~~ **Closed by D9** — the admin, via §4.2 "manage users".
11. ~~**Who reviews the audit logs?**~~ **Closed by D9** — the admin, via §4.2 "review audit
    logs". §6's `audit_logs` row now points at that reader.
12. ~~**Does "monitor processing activities" survive?**~~ **Closed by D9** — it returned with
    §4.2.
13. ~~**`roles` with one account class.**~~ **Closed by D9** — two account classes exist again.
    The *admin* question is **closed by D22**: it is a `users.role` enum, not a `roles` row or a
    boolean.

### Consequences of D8 (sample UI is the build list) — closed

14. ~~**The three "Admin" strings.**~~ — **superseded by D9**; the wording is valid again. Folded
    into question 18, which D11 closed: the sample is the admin dashboard, so the strings stay as
    written.
15. ~~**§5 steps 3–8 have no design to copy.**~~ **Closed by D16 (2026-12-07)** — D8 is lifted
    for the step-8 screen only; it is designed from the §5 flow (scanned page, 45 fields under D48,
    per-field confidence, accept/reject/correct).
16. ~~**Controls in the sample with nothing behind them.**~~ **Closed by D15 (2026-12-07)** —
    dead interactive controls are deleted, not reproduced. The workflow strip remains as a
    non-interactive display; "View all" links to the user's own full list.

### New items opened by D9 — closed

17. ~~**"အကောင့်ဖွင့်တာ လဲ admin ကပဲ လုပ်မယ်" — which "account"?**~~ **Closed by D12
    (2026-12-07) — Reading A.** The admin creates and manages system user accounts only.
    Customer bank-account records remain the user's workflow: the user fills, verifies and
    corrects them (§5 step 8), and the admin does not approve those records.
18. ~~**Is `ui-reference/` the admin design or the user design?**~~ **Closed by D11
    (2026-12-07)** — it is the admin dashboard at full scope. The General User gets a
    permission-reduced version of the same visual language (own summary, own records only).
19. ~~**"အားလုံး အသေးစိတ်" — form image in the detail view.**~~ **Closed by D14 (2026-12-07)** —
    the detail view shows the original scanned page next to the extracted/verified values.





