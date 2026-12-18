# D50 ? Consent-gated local training pool

**Date:** 2026-12-18
**Status:** Accepted
**Related:** D11, D17, D20, D26, D28, D31, D32, D34, D39, D41, D45, D47, D51

## Context

The product needs a continuous local improvement loop: scans that a bank user has
explicitly verified can improve the local extraction models without any external cloud
AI API. The D17/D20 200-form anonymised evaluation corpus is reserved for
evaluation/regression only (D26, D28) and must never be used as training data.

Real customer form data is sensitive (A4.3, D32/D34/D45). A training store therefore
needs explicit per-form consent, encryption at rest, bounded retention, owner
withdrawal, administrator review before export, and an audit trail that never contains
labels, crops or customer PII.

## Decision

1. **Explicit consent on upload.** `POST /api/forms?filename=...` accepts an optional
   `training_consent=true|false` query parameter (default `false`). `bank_forms` and
   `FormRow` carry `training_consent`; legacy rows default to `false`. The Uploads page
   shows an unchecked opt-in checkbox and the API client appends
   `training_consent=true` only when the user opts in. Consent is per form and can be
   withdrawn by the owner at any time with
   `DELETE /api/forms/{form_id}/training-consent`; withdrawal sets the flag off and
   hard-deletes every training sample for that form. Other users get 404 and an
   administrator gets 403; the withdrawal is audited as `training` with counts only.

2. **Separate 11th collection with a hard-delete exception to D31.**
   `training_samples` is an explicitly documented exception to D31's soft-delete rule:
   owner consent withdrawal, administrator erasure and retention expiry
   (`expires_at <= now`) physically delete documents. This keeps personal training
   material from lingering after consent ends. The collection has unique `sample_id`,
   `(form_id, kind)`, `(field, kind, status)`, `(status, expires_at)` and `expiry`
   indexes and still carries the standard timestamp fields. `sample_id` is
   `SMP-<16 hex>`.

3. **Capture only after approved consent, best-effort.** At approval time
   (`VerificationService`, D41) the backend reads the stored scan and calls the local
   engine's `capture_training_samples(image, verified_fields)` hook only when the form
   has `training_consent=true`, the global `OPENFLOW_TRAINING_CAPTURE_ENABLED` switch is
   true, and storage/engine/pool dependencies are present. `pipeline.training_capture`
   returns `{field, kind, label, crop_png}` candidates cropped from the canonical
   template boxes for selected D51 handwriting fields, selected checkbox values and
   single-digit provisional digit/int fields; unreliable aligned pages return none.
   Candidate validation requires a real PNG signature, supported field/kind, non-empty
   label (<=300 chars; digit labels must be one digit) and crop <=
   `OPENFLOW_TRAINING_MAX_CROP_BYTES` (default 250,000). Duplicate `(field, kind)`
   candidates for one form are skipped; at most
   `OPENFLOW_TRAINING_MAX_SAMPLES_PER_FORM` (default 80) are stored. Any capture or
   validation failure is swallowed and logged by exception type only: it can never block
   approval or customer persistence. Rejections never capture.

4. **Encryption with type/field-bound AAD.** Labels and crop bytes are encrypted with
   the existing AES-256-GCM key (D32/D34) through new binary helpers
   `FieldCipher.encrypt_bytes/decrypt_bytes` with `encb:v1:<nonce>:<ciphertext+tag>`.
   Label AAD is `training.label.<field>` and crop AAD is `training.crop.<field>`, so a
   ciphertext cannot be moved between fields or between labels/crops. Metadata (form,
   owner, field, kind, status, `crop_size_bytes`, expiry/review timestamps) remains
   queryable; labels and crops never appear in list/stats/review responses or audit
   details. Retention defaults to 180 days (`OPENFLOW_TRAINING_RETENTION_DAYS`).

5. **Administrator-only review and export.** All `/api/training/*` routes require an
   administrator: `GET /stats`, `GET /samples?status=&page=&limit=`,
   `POST /samples/{sample_id}/review` (`approve`/`reject`, pending -> reviewed once,
   404/409 on missing/conflict), `POST /purge`, `DELETE /erase/{form_id}` and
   `GET /export`. Samples start `pending`. Only `approved` and non-expired samples are
   exported, as a ZIP containing `manifest.jsonl` (sample/form/field/kind/label/crop
   path) and `crops/<sample_id>.png`, returned as an attachment with
   `Cache-Control: no-store`. Expired rows are purged during list/export; the export is
   a local administrator download, never an external transfer. Audit actions are the
   new non-PII `training` and `model` vocabulary values, with details limited to
   operations, counts, sample IDs, form IDs, fields and statuses.

6. **Evaluation corpus isolation and privacy.** D17/D20/D26 corpus forms are never
   routed into this pool and never used for training; only explicitly consented
   production uploads approved by a human can enter it. No real filled sample, crop or
   label is committed to the repository or used in automated tests; tests use synthetic
   bytes only. Supplied real samples used for any ad-hoc smoke check remain temporary
   outside the repo and are deleted afterwards.

## Consequences

- Backend schema grows from ten to eleven collections; `scripts/init-db.py` creates
  the new indexes. Existing APIs add `training_consent` and the owner withdrawal route.
- Local model retraining/calibration tools consume only the admin-approved export ZIP;
  model artifacts are versioned through the D51 registry and never promoted
  automatically.
- The pool starts empty and requires human review; no production accuracy claim follows
  from capture existing. D20/D28 measurement remains pending.
