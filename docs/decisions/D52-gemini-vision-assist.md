# D52 — Bank-authorised Gemini vision assist (amends D6, D18, D51)

**Date:** 2026-12-21
**Status:** Accepted
**Amends:** D6 (local-only AI), D18 (recognition boundary, as amended by D51), D51 (handwriting suggestions)
**Refines:** D20/D28 (measurement), D32/D34/D45 (PII handling), D39/D40 (engine contract), D46/D49 (alignment fail-safes)

## Context

The product owner asked whether the scan/upload engine could use a cloud Gemini API because
local extraction accuracy looked weak, especially for free-text handwriting. The owner then
confirmed the bank has authorised Gemini's use and chose it as the primary engine, with only
field crops sent to the model.

Until now D6, D18 and A8 required fully local AI with no external cloud AI API, and D51
shipped only a synthetic-font bootstrap handwriting model. This record documents the
amendment explicitly rather than silently changing the contract. It does **not** claim
Gemini is more accurate: real accuracy on this bank's forms and Burmese handwriting has
not been measured, and D28 remains unset until the D20 corpus comparison exists.

## Decision

1. **Scope-limited amendment of D6/D18/A8.** Gemini may be used as an optional extraction
   assist only when `OPENFLOW_GEMINI_ENABLED=true` and the deployment is bank-authorised.
   It is not a general licence for arbitrary cloud AI services: only the configured Gemini
   endpoint is used. When the flag is false (the default), the system behaves exactly as
   before with the local engine only. The bank's written authorisation, Google data-processing
   terms, region/retention terms and any customer-consent wording are kept outside the
   repository by the bank; this record notes that they are required.

2. **Primary with local fallback.** When enabled, Gemini is the primary engine and the local
   engine remains the fallback (`OPENFLOW_GEMINI_FALLBACK_LOCAL=true` by default). If Gemini
   fails (network, HTTP error, invalid response, no crops) the local engine result is
   returned and marked with `gemini_fallback_local` plus
   `image.page.fallback_from = "gemini"`. With fallback disabled, extraction returns the
   normal 503 engine-unavailable error. Local D50 training capture stays local and is
   delegated to the local engine.

3. **Data minimisation: field crops only.** The adapter preprocesses the scan locally to the
   canonical template page and sends **only per-field crops** of template boxes as PNG
   inline images - never the whole scan, the raw upload or the reference page. Only fields
   the backend can legally accept are requested: machine-capable fields for the template
   version, NRC digit groups when the template defines them, and the D51 selected manual
   text fields. Manual fields outside D51 (NRC, phone on the real template, branch, other
   IDs) are neither sent nor accepted. If page alignment is unreliable (D46/D49 warnings),
   no crop is sent at all and the local fail-safe path is used. Defaults cap the request at
   40 crops and 2,000,000 bytes per crop.

4. **Unchanged output contract and mandatory human review.** The adapter returns the same
   45-key engine payload. Values are accepted only for allowed fields and only when they
   match the template vocabulary, an ISO date, digits or a whole number; unknown fields,
   malformed values and confidence outside 0–1 are dropped. Confidence is Gemini's score
   multiplied by local alignment confidence. Every accepted handwriting value adds
   `handwriting_suggested:<field>`, so the backend continues to add
   `handwriting_suggested` and `human_verification_required` warnings and the `< 0.75`
   low-confidence flag. Nothing is auto-approved. `engine_version` is the local engine
   version plus `+gemini`, and `image.page.method` is `gemini_field_crops` with provider and
   model metadata.

5. **Secrets and audit.** `OPENFLOW_GEMINI_API_KEY` is a secret from the environment or
   secret store only, sent in the `x-goog-api-key` header - never in the URL, repository,
   frontend bundle, logs, errors or API responses. The response never contains the key, the
   prompt or raw crops; the backend logs/audits only non-PII operation metadata as before.
   Production startup (`validate_production`) requires the key, a model name and an https
   API base when the assist is enabled, and rejects placeholder keys. CORS remains an exact
   origin allowlist.

6. **Unverified limits (must not be reported as done).** Gemini's accuracy on Burmese
   handwriting and the M CB form is unmeasured; the adapter is covered by mocked tests only
   (no API key or network in CI). A comparison on the D20 200-form corpus (anonymised,
   evaluation-only) is required before any accuracy claim or D28 threshold. Until then the
   assist is an optional pilot feature, and synthetic or dummy data only should be used in
   the Vercel/Render testing deployment.

## Consequences

- The architecture is no longer "local AI only" for deployments that enable this flag; the
  specification and privacy documentation must say so plainly.
- Customer form crops - which contain PII - leave the deployment for Google when enabled.
  That is a material privacy change that depends on the bank's authorisation, contracts and
  retention terms, not on this code alone.
- The local engine, template calibration, D50 pool and evaluation harness remain necessary:
  they are the fallback, the training source and the only way to measure whether Gemini
  actually improves accuracy.
- No frontend change is needed: the extraction response shape is unchanged.
