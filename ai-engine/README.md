# AI engine — structured field extraction

Implements the local pipeline of §5 under three binding decisions:

- **D18** — no Burmese handwriting model. Only digits, checkboxes and a fixed
  vocabulary are recognised; full name and address are entered or corrected by the user.
- **D27** — one printed form template for all four branches. Field boxes are defined
  once and versioned with that template.
- **D28** — the accuracy threshold is measured in Phase 1.5, not guessed.

Phase 6 is delivered (D39). The engine is local-only and returns field values with
per-field confidence plus evidence; it never writes to MongoDB and never calls RPA.
No external Cloud AI API is used (§8). The backend consumes `extract_form` through
`backend/app/services/engine.py` for Phase 7 orchestration (D40): it validates the
result and stores an encrypted draft, and drops `evidence` before persistence/audit.

## Pipeline

```
image bytes/path
  -> preprocess.py   decode PNG/JPEG/TIFF/WebP, EXIF orientation, locate page frame
                     (OpenCV contours), perspective-warp to the canonical template page
  -> digits.py       illumination flattening, Otsu ink mask, grid-line/noise filtering,
                     MNIST-style normalisation, local NumPy MLP digit classification
  -> checkbox.py     ink-density reading of the account_type checkbox group
  -> extract.py      assemble the eight D10 fields + confidence + evidence + warnings
```

| Module | Purpose |
|--------|---------|
| `pipeline/template.py` | loads and validates `models/template_v1.json` |
| `pipeline/preprocess.py` | image decode and page-frame alignment; fallback warns `page_frame_not_detected` |
| `pipeline/segmentation.py` | shared ink mask and border/speck filtering |
| `pipeline/digits.py` | digit cell reading, MNIST-style canvas, `DigitClassifier` |
| `pipeline/checkbox.py` | checkbox group reading, ambiguous-mark detection |
| `pipeline/extract.py` | `extract_form(...) -> ExtractionResult` (the public entry point) |
| `pipeline/evaluate.py` | D28 evaluation harness over a JSONL manifest |
| `pipeline/__main__.py` | CLI: `python -m pipeline <image>` |

### Output contract

`extract_form(source, template=None, classifier=None)` returns eight field keys
(§6.1/D10):

| Field | Value from engine |
|-------|-------------------|
| `full_name`, `address` | `None` — human-entered (D18) |
| `branch` | `None` — taken from the uploader's profile (D13) |
| `nrc_number` | `None` — letters are human-entered; digit groups are returned in `nrc_digits` (`township`, `serial`) per §6.2 |
| `date_of_birth` | ISO `YYYY-MM-DD` when the 8 cells read as a valid DDMMYYYY date, else `None` with a warning |
| `phone_number` | digit string (no formatting), `None` if blank |
| `account_type` | `Savings` or `Current`, `None` if no box is marked |
| `initial_deposit` | whole-kyat integer, `None` if blank |

`confidence` has the same eight keys: `None` for machine-not-read fields, otherwise
alignment confidence multiplied by recognition confidence (0–1). The result also
carries `template_version`, `engine_version`, `warnings`, `image` (page detection info),
`field_boxes` (canonical boxes/cells for the D14 overlay), `evidence` (per-cell digits
and confidences, checkbox ink ratios) and `timings_ms`.

Warnings are explicit rather than silent: `page_frame_not_detected`,
`date_of_birth_invalid`, `date_of_birth_incomplete`, `digit_gap:<field>`,
`digit_count_below_minimum:<field>`, `digit_count_out_of_range:<field>`,
`account_type_ambiguous`.

## Template

`models/template_v1.json` is the **provisional** single form template
(`v1-provisional`, canonical 1000×1414 px, A4 proportions), rendered for reference in
`models/template_v1_preview.png`. No scan of the bank's actual printed form is in the
repository yet, so its cell coordinates are provisional. Calibrating to the real form
means shipping a new template JSON and version string; no engine code changes.
`account_type` is a two-box checkbox group; branch is not on the form.

## Digit model

`models/digit_mlp_v1.npz` is a 784–96–10 ReLU MLP (285 KB) evaluated with NumPy at
runtime. It was trained offline with `tools/train_digit_model.py` from MNIST (public
benchmark) plus 4,000 synthetic system-font glyphs (no customer data, no bank corpus,
no training in deployment). Saved metadata: MNIST test accuracy 0.9770, synthetic font
pool accuracy 0.9998. `DigitClassifier` only reads the artifact.

## Evaluation harness (D28)

`pipeline/evaluate.py` reads a JSONL manifest (`{"image": "...", "labels": {...}}`,
paths relative to the manifest) and reports **raw per-field accuracy** separately for:

- `field_box_detection` — page-frame/template alignment rate, method breakdown and mean confidence
- `digits` — `date_of_birth`, `phone_number`, `initial_deposit`, plus `nrc_township` / `nrc_serial`
- `checkbox_vocabulary` — `account_type` accuracy and confusion table

No numeric threshold is applied or implied (`threshold_applied: false`). Labels may
give `nrc_number` in full (e.g. `12/ABC(N)123456`) or explicit `nrc_township` /
`nrc_serial`. Manual/uploader fields are excluded from scoring.

```powershell
# from ai-engine/
..\.venv\Scripts\python.exe -m pipeline.evaluate --manifest ..\eval\manifest.jsonl --output report.json
```

The 200-form anonymised corpus (D20) is not in the repository yet, so the real D28
measurement is pending. Synthetic forms are used only for unit tests and harness
validation; their results are not a substitute for the corpus measurement.

## Commands

From `ai-engine/`:

```powershell
..\.venv\Scripts\python.exe -m pytest -q
..\.venv\Scripts\ruff.exe check .
..\.venv\Scripts\python.exe -m pipeline path\to\form.png
..\.venv\Scripts\python.exe tools\synthetic_form.py --blank --output preview.png
..\.venv\Scripts\python.exe tools\train_digit_model.py --data-dir <mnist gz dir>
```

Development tools live in `tools/` and are never imported by the runtime. The installed
Python 3.14.8 environment runs the stack (OpenCV/NumPy/Pillow), so the D30 Python 3.11
switch was not required.
