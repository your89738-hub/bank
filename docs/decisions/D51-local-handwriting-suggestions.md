# D51 ? Local Burmese handwriting suggestions and model registry

**Date:** 2026-12-18
**Status:** Accepted
**Amends:** D18, D20, D26, D39, D48, D50
**Refines:** D27, D28, D46, D49

## Context

D18 originally limited machine recognition to digits, checkboxes and a fixed vocabulary
and excluded a Burmese handwriting model. The product owner explicitly authorized
amending D18 so that selected manual text fields may receive local Burmese handwriting
suggestions that a human must verify. Recognition must stay fully local/offline (no
cloud AI API), must never read excluded fields with format rules, and must not use the
D17/D20 evaluation corpus for training.

## Decision

1. **Amendment to D18 (suggestions only, verification unchanged).** A compact
   NumPy-only local handwriting recognizer may produce text suggestions for the selected
   manual fields `full_name`, `address`, `father_name`, `product_name`,
   `permanent_address`, `sector`, `company_name`, `designation`, `minor_name`,
   `minor_relationship`, `nominee_name`, `nominee_address`, `nominee_relationship`,
   `introducer_name` and `introducer_2_name`. NRC, phone, e-mail, passport/account
   numbers and all digit/checkbox fields remain excluded. Every suggestion is a
   proposal: the engine emits a `handwriting_suggested:<field>` warning and per-field
   confidence, and the backend adds `handwriting_suggested` and
   `human_verification_required` warnings to validation. Human verification at workflow
   step 8 stays mandatory; suggestions are never auto-approved. Engine version becomes
   `openflow-ai-0.7.0`.

2. **Engine extraction and contract.** Manual template fields in the selected list are
   cropped from the canonical page. Added-ink detection compares the ROI with the
   template's blank reference image (threshold 40 after printed-rule/speck cleanup) so
   blank forms and printed rules do not produce suggestions; if added ink is present
   the reading is returned only when the recognizer produces non-empty text with
   confidence >= 0.50. Evidence stays `kind: manual` and may include a `handwriting`
   diagnostic block (never persisted by the backend). Confidence is alignment
   confidence multiplied by recognition confidence; the backend's existing `< 0.75`
   rule emits `low_confidence_read` for uncertain suggestions. Backend parsing accepts
   a manual value/confidence only when the matching `handwriting_suggested:<field>`
   warning exists and the field is in the D51 list; otherwise the D18/D48 contract
   errors remain. Existing format and cross-field validation still runs on suggestions.

3. **Line recognizer and shipped artifact.** `pipeline/handwriting.py` normalizes a
   line strip to height 32 (ink-positive features), cuts 16x32 windows with stride 8,
   scores each window with a compact MLP (`handwriting_line_v1.npz`) and decodes with
   greedy CTC-style collapse (repeat collapse + blank index 0). `tools/train_handwriting_model.py`
   bootstraps the model from synthetic lines rendered with installed Myanmar system
   fonts through Pillow without `raqm` shaping, and can fine-tune from an approved D50
   export ZIP. It never trains at runtime and never uses D20 corpus data. Synthetic
   window accuracy is a plumbing signal only; **real Burmese handwriting accuracy is
   not claimed** until labelled production handwriting is captured, trained and
   evaluated locally.

4. **Model registry and active model wiring.** `models/registry.json` registers models
   by kind (`digit`, `checkbox`, `handwriting`) with file, version, status
   (`active`/`candidate`/`shadow`/`archived`), SHA-256 and registration metadata.
   `pipeline/model_registry.py` verifies all active artifacts and hashes, resolves the
   active path at load time, and provides the offline CLI
   `python -m pipeline.model_registry list|verify|register|approve|rollback` with
   approval/rollback history. The digit classifier, checkbox reader and handwriting
   recognizer resolve their active artifacts through this registry rather than
   hard-coded active filenames. The shipped active models are `digit_mlp_v1.npz`,
   `checkbox_calibration_v1.json` (D46 defaults threshold 0.03/scale 0.02 until
   measured samples exist) and `handwriting_line_v1.npz`.

5. **Offline retraining/calibration tools.** `tools/retrain_digit_model.py` reads an
   approved D50 export ZIP, uses only `digit` samples, performs a deterministic frozen
   form-grouped holdout (no form on both sides) and writes a candidate `.npz`
   (`digit-mlp-v2`) for explicit registry review. `tools/calibrate_checkbox.py` computes
   threshold/scale from marked/unmarked ink ratios and writes a versioned calibration
   JSON candidate; with no labelled data it preserves the D46 defaults. Neither tool
   promotes models automatically or reads the evaluation corpus.

6. **Frontend and audit vocabulary.** The Uploads page adds the optional training
   consent checkbox, `FormRow` carries `training_consent`, `api.uploadForm(file,
   trainingConsent)` adds the query flag only when opted in, and the audit UI/types
   recognize the new `training` and `model` action labels.

## Consequences

- Free-text fields can now show local suggestions, but the verification screen remains
  the sole approval gate and every suggestion carries explicit human-verification
  warnings.
- The repository ships a synthetic bootstrap handwriting model only; real handwriting
  accuracy, real calibration and D28 thresholds remain unmeasured pending labelled
  local data and the D20 evaluation corpus.
- Model updates are auditable, hash-checked, offline and reversible via registry
  approve/rollback; no runtime training or external AI API is introduced.
