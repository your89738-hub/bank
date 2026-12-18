# Tests

Phase 1.5 measures the pipeline against the 200-form corpus (D20, D28):

- field-box detection
- digit fields: date of birth, phone number, initial deposit (plus NRC digit groups)
- checkbox / fixed vocabulary: account type

Until the threshold is recorded in `ARCHITECTURE.md` (D28), `pipeline/evaluate.py`
reports raw per-field accuracy rather than pass/fail.

## Automated tests

`pytest` from `ai-engine/` runs unit and integration tests against the provisional
template and synthetic forms rendered by `tools/synthetic_form.py`:

- `test_template.py` — template loading and validation, required `reference_image`
  (missing/unreadable/wrong-size rejection)
- `test_preprocess.py` — decoding (PNG/JPEG/TIFF/WebP, EXIF, alpha), page-frame warp,
  fallback warning, skew/noise robustness, shadow/vignette normalization, nested outer
  frame preference, all four page orientations, missing-reference warning, D49 local
  feature alignment for perspective/rotated/cropped synthetic photos and unrelated-image
  rejection
- `test_digits.py` — model artifact, digit segmentation, blank/noise/border handling,
  border-sliver removal, large hollow `0` retention
- `test_checkbox.py` — blank/marked/both-marked/tiny-speck checkboxes, inset printed
  outlines remaining blank/unambiguous
- `test_extract.py` — full D10 field contract, warnings, formats, skew/JPEG, previously
  failing seeds, shadow/vignette, nested frame, all four orientations, internal digit
  gap suppression (phone/deposit/NRC), low-confidence stub classifier, orientation
  suspect/unverified and missing page-frame value withholding, D49 synthetic-photo
  feature alignment with low-confidence cap
- `test_evaluate.py` — manifest parsing, raw per-field accuracy report, CLI

Synthetic forms verify the pipeline wiring and regression conditions (D46/D49); they
are **not** the bank's evaluation corpus. The real 200-form corpus measurement remains
pending until the anonymised forms and calibrated real template are supplied.
