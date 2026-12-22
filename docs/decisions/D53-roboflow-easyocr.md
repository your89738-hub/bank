# D53 — Bank-authorised Roboflow EasyOCR workflow (extends D52)

**Date:** 2026-12-22
**Status:** Accepted
**Extends:** D52 (bank-authorised cloud vision assist)
**Refines:** D18/D51 (recognition boundary), D20/D28 (measurement), D32/D34/D45 (PII handling)

## Context

After D52 added the Gemini assist, the product owner supplied the Roboflow workspace's
hosted EasyOCR workflow integration (`serverless.roboflow.com/<workspace>/workflows/
<workflow-id>`) and confirmed the bank authorises its use as well. This is a second
external cloud AI provider, so it needs its own recorded decision rather than an implicit
reuse of D52's Gemini authorisation.

EasyOCR recognises text, not check marks, and its Burmese handwriting accuracy is
unverified. The workflow's exact response schema is also unverifiable here without a live
API key.

## Decision

1. **Second authorised provider, same constraints.** Roboflow is enabled only with
   `OPENFLOW_ROBOFLOW_ENABLED=true` plus API key, workspace and workflow ID from the
   environment/secret store. Only one assist may be enabled at a time
   (`OPENFLOW_GEMINI_ENABLED` and `OPENFLOW_ROBOFLOW_ENABLED` together fail production
   validation). When disabled (the default) the local engine is the only engine.

2. **Data minimisation unchanged (D52).** The adapter preprocesses locally to the
   canonical template page and sends **only per-field crops as base64 PNG inputs** - no
   whole scan, raw upload or reference page. Unreliable page alignment sends nothing and
   uses the local fail-safe. Crop count/byte caps match D52 (40 crops / 2,000,000 bytes
   by default).

3. **Text-only scope.** Because EasyOCR reads text and not marks, checkbox groups are
   neither sent nor accepted from this provider. Digit, date, NRC-group and D51
   handwriting crops are sent; raw OCR text is normalised first (digits extracted, dates
   converted from DDMMYYYY to ISO, handwriting trimmed) and then goes through the same
   contract checks as D52. Invalid or out-of-range values are dropped.

4. **Primary with local fallback.** The local engine remains the fallback
   (`OPENFLOW_ROBOFLOW_FALLBACK_LOCAL=true`), marked `gemini_fallback_local` /
   `fallback_from: gemini` (the shared fallback marker name is kept for compatibility)
   and with `engine_version` ending `+roboflow` and `image.page.method =
   roboflow_field_crops`, provider `roboflow`. Without fallback, failures return 503.
   Handwriting text still adds `handwriting_suggested:<field>` and the backend still adds
   `human_verification_required`; nothing is auto-approved.

5. **Secrets and audit.** The key travels only in the `Authorization: Bearer` header,
   never in the URL, repository, frontend, logs, errors or API responses. Responses never
   include prompt, crops or key. The same non-PII audit rules as D52 apply.

6. **Unverified limits.** The workflow response parser accepts the common
   `text`/`confidence` keys because the live schema is unknown; the base64 input form and
   Burmese handwriting accuracy must be verified with a real key on synthetic data before
   any claim. Mocked tests only in CI. A D20-corpus comparison is required before an
   accuracy claim or D28 threshold. Bank contracts, retention and consent terms stay
   outside the repository.

## Consequences

- Two cloud providers are now authorised; configuration decides which one (or neither)
  is active, and both keep the local fallback.
- Roboflow cannot supply checkbox values, so checkbox fields remain local-only for that
  deployment.
- As with D52, enabling this means customer PII leaves the deployment to a third party;
  that depends on the bank's authorisation and agreements, not on this code alone.
