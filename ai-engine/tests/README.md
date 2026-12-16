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

- `test_template.py` — template loading and validation
- `test_preprocess.py` — decoding (PNG/JPEG/TIFF/WebP, EXIF, alpha), page-frame warp,
  fallback warning, skew/noise robustness
- `test_digits.py` — model artifact, digit segmentation, blank/noise/border handling
- `test_checkbox.py` — blank/marked/both-marked/tiny-speck checkboxes
- `test_extract.py` — full D10 field contract, warnings, formats, skew/JPEG
- `test_evaluate.py` — manifest parsing, raw per-field accuracy report, CLI

Synthetic forms verify the pipeline wiring; they are **not** the bank's evaluation
corpus. The real 200-form corpus measurement remains pending until the anonymised forms
are supplied.
