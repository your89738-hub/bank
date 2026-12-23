# D54 — Cloud AI assists rescinded: local-only AI restored

**Date:** 2026-12-23
**Status:** Accepted
**Rescinds:** D52 (Gemini vision assist), D53 (Roboflow EasyOCR workflow)
**Reaffirms:** D6 (local AI on CPU), D18 (as amended by D51 only), D32/D34/D45 (PII handling)
**Related:** D39–D51

## Context

D52 and D53 had authorised two external cloud vision providers for field-crop reading
after the product owner reported bank authorisation. The owner has now asked for those
cloud AI designs to be removed. The local engine remains the intended runtime, and the
handwriting improvement work continues offline (Colab training) with the resulting
models deployed locally.

Keeping the decision records is deliberate: the binding table records history, so D52
and D53 stay visible but marked rescinded instead of being deleted.

## Decision

1. **D52 and D53 are rescinded.** The Gemini and Roboflow adapters, configuration,
   tests, environment templates and runbook instructions are removed. The backend uses
   `LocalExtractionEngine` only.
2. **No external AI API in the runtime.** D6/D18/A8 stand as originally written (with
   D51's local handwriting-suggestion amendment only). Field images, crops and PII stay
   inside the deployment.
3. **Offline training stays allowed.** Training in Colab or another GPU environment
   (`ai-engine/training/`) is an offline activity; any resulting model must run locally
   inside the deployment and pass the D50/D51 registry and D28 evaluation before use.
4. **History is preserved.** The D52/D53 records and table rows remain, marked
   "Rescinded by D54". The Vercel/Render *deployment* configuration is not removed by
   this decision (it is hosting, not cloud AI).

## Consequences

- The backend loses the optional cloud assists; extraction returns to the local engine
  and its existing confidence/fail-safe behaviour.
- Handwriting accuracy improvements now depend entirely on local training and
  evaluation, which remains unmeasured until labelled data exists.
- No customer PII is sent to an AI provider under the current configuration.
