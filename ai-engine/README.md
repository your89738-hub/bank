# AI engine — structured field extraction

Implements the local pipeline of §5 under three binding decisions:

- **D18 as amended by D51** ? digits, checkboxes and fixed vocabulary are machine-read;
  15 selected manual text fields may receive local Burmese handwriting suggestions with
  mandatory human verification; other free text remains user-entered. Real handwriting
  accuracy is not claimed (synthetic bootstrap only).
- **D50** ? consent-gated local training pool: approved consented forms can yield
  encrypted crops/labels for administrator review, separate from the D20 evaluation
  corpus; capture never blocks approval.
- **D51** ? model registry (`models/registry.json`) with SHA-256 integrity and offline
  approve/rollback CLI; active models resolve through it.
  vocabulary are recognised; full name and address are entered or corrected by the user.
- **D27** — one printed form template for all four branches. Field boxes are defined
  once and versioned with that template.
- **D28** — the accuracy threshold is measured in Phase 1.5, not guessed.
- **D48** — the default template is the real M CB blank form (`v2-mcb-2026`) and the
  contract carries 45 fields; real-form accuracy is still unmeasured.
- **D49** — real phone photos that defeat contour/orientation detection get a local
  SIFT feature-homography fallback with a low-confidence cap; unverified alignment still
  withholds values (D46).

Phase 6 is delivered (D39). The engine is local-only and returns field values with
per-field confidence plus evidence; it never writes to MongoDB and never calls RPA.
No external Cloud AI API is used (§8). The backend consumes `extract_form` through
`backend/app/services/engine.py` for Phase 7 orchestration (D40): it validates the
result and stores an encrypted draft, and drops `evidence` before persistence/audit.

## Pipeline

```
image bytes/path
  -> preprocess.py   decode PNG/JPEG/TIFF/WebP, EXIF orientation, locate page frame
                     (illumination-normalized Otsu + Canny contours, aspect-ranked),
                     match orientation against the template reference image,
                     perspective-warp to the canonical template page; when that
                     path is unreliable, local SIFT feature-homography fallback
                     against the same reference with geometry/correlation checks
  -> digits.py       illumination flattening, Otsu ink mask, grid-line/sliver/frame
                     filtering, MNIST-style normalisation, local NumPy MLP digit
                     classification with per-cell top-2 margin
  -> checkbox.py     ink-density reading of each template checkbox group using the
                     active calibration artifact
  -> handwriting.py  local Burmese line suggestion for selected manual fields
                     (added-ink vs blank reference, 16x32 windows stride 8, MLP,
                     greedy collapse; human verification mandatory)
  -> extract.py      assemble the 45 D48/D51 fields + confidence + evidence + warnings,
                     applying gap and unreliable-page fail-safes
```

| Module | Purpose |
|--------|---------|
| `pipeline/template.py` | loads and validates `models/template_mcb_v2.json` (default) or `models/template_v1.json` (provisional), plus each required `reference_image` |
| `pipeline/preprocess.py` | image decode; shadow-tolerant page-frame detection; reference-image orientation matching; local SIFT feature-homography fallback for real photos (D49); fallback warning `page_frame_not_detected` |
| `pipeline/segmentation.py` | shared ink mask, border-line/sliver and hollow-frame filtering |
| `pipeline/digits.py` | digit cell reading with confidence margin, MNIST-style canvas, `DigitClassifier` |
| `pipeline/checkbox.py` | generic checkbox-group reading, ambiguous-mark detection, active calibration artifact |
| `pipeline/handwriting.py` | D51 local Burmese line recognizer, added-ink mask and field reader |
| `pipeline/model_registry.py` | model registry verification, active path resolution and offline CLI (D50/D51) |
| `pipeline/training_capture.py` | D50 best-effort candidate cropping from an approved consented form |
| `pipeline/extract.py` | `extract_form(...) -> ExtractionResult` (the public entry point; generic by template field kind) |
| `pipeline/evaluate.py` | D28 evaluation harness over a JSONL manifest |
| `pipeline/__main__.py` | CLI: `python -m pipeline <image>` |

### D46 precision and fail-safes

- **Page detection** flattens illumination before thresholding, keeps nested contours
  (`RETR_LIST`) so the inner printed frame is not hidden by an outer rectangle, and
  ranks quads by `polygon_area * exp(-12 * aspect_error)` where the aspect error is
  computed from side lengths and tolerates 90° rotation.
- **Orientation** compares four cyclic corner-shift warps with the template's
  `reference_image` (illumination-normalized 100×141 thumbnails). A best correlation
  `< 0.55` or runner-up margin `< 0.15` warns `page_orientation_suspect`; an unusable
  reference warns `page_orientation_unverified`. `image.page` exposes
  `orientation_shift`, `orientation_correlation` and `orientation_margin` (`None` for
  fallback alignment).
- **Unreliable pages:** when `page_frame_not_detected`, `page_orientation_suspect` or
  `page_orientation_unverified` is present, all machine values, NRC digit groups and
  confidences are withheld (`None`); diagnostics stay in `evidence`, which the backend
  drops.
- **Digit gaps:** any digit field (`digit_cells`, `date_digits`, `integer_digits`) and the
  NRC digit groups are withheld when any internal blank cell is found
  (`digit_gap:<field>`); a shorter number is never returned as if complete.
- **Low confidence:** any non-empty digit cell with confidence `< 0.80` or top-2
  margin `< 0.20` adds `digit_low_confidence:<field>`; the backend maps it to a
  `low_confidence_read` warning and also flags fields with confidence `< 0.75`.
- **Frames and slivers:** border-touching thin components are discarded as printed
  borders/slivers; a large hollow component is discarded as a frame only when all four
  bbox corners contain component pixels, so a large handwritten `0` is preserved.

### D49 real-photo feature alignment

- **When it runs:** only after the primary D46 path emits an unreliable-page warning
  (`page_frame_not_detected`, `page_orientation_suspect` or `page_orientation_unverified`)
  and the template reference image is available. Flat scans and D46 rotations keep the
  existing path and metadata.
- **Local alignment:** OpenCV SIFT runs in-process (no external API). Input matching is
  capped at 1400 px on the longest side with ≤5000 features, Lowe ratio test `0.75`,
  RANSAC `5.0` px. Acceptance requires ≥24 good matches, ≥40 inliers, ≥25% inlier ratio,
  an invertible finite homography, a convex projected page covering 0.15–3.0× image area
  with ≥50% page / ≥15% image overlap, and ≥0.25 reference thumbnail correlation.
- **Success metadata:** `image.page.method = "feature_homography"`, projected corners,
  area ratio, `orientation_correlation`, and null `orientation_shift`/
  `orientation_margin`. Alignment confidence is clamped to `0.55–0.74`; the `0.74` cap is
  below the backend `0.75` low-confidence threshold, so every field from this path gets
  the low-confidence warning/highlight for human verification.
- **Failure is safe:** SIFT unavailable, unrelated image, weak/inconsistent geometry or
  low correlation leaves the original D46 detection/warp/warning intact, so machine
  values stay withheld. No new warning code or output field is added.


### Output contract

`extract_form(source, template=None, classifier=None, handwriting=None)` returns all 45 D48 field keys
(`FIELD_ORDER`; the original eight D10 keys first). The template decides which fields
are machine-read; absent or unread fields stay `None`:

- `branch` is always `None` (uploader profile, D13). `nrc_number` and most manual text
  fields stay `None`; 15 selected D51 text fields (`full_name`, `address`,
  `father_name`, `product_name`, `permanent_address`, `sector`, `company_name`,
  `designation`, `minor_name`, `minor_relationship`, `nominee_name`, `nominee_address`,
  `nominee_relationship`, `introducer_name`, `introducer_2_name`) may return a local
  handwriting suggestion with confidence only when added ink differs from the blank
  reference, the model output is non-empty and confidence >= 0.50, plus warning
  `handwriting_suggested:<field>`. Every suggestion requires human verification.
- On the default `v2-mcb-2026` template the 14 machine fields are `date_of_birth`,
  `form_date`, `account_type`, `account_type_2`, `account_type_3`, `currency`, `gender`,
  `marital_status`, `nationality`, `education`, `occupation`, `source_of_income`,
  `estimated_annual_income` and `minor_date_of_birth`. `phone_number` and
  `initial_deposit` stay `None` there (manual/optional).
- On `v1-provisional`, `phone_number` (digit string) and `initial_deposit` (whole-kyat
  integer) are also machine-read; `nrc_number` stays `None` with its digit groups in
  `nrc_digits` (`township`, `serial`). On `v2-mcb-2026`, `nrc_digits` is
  `{township: None, serial: None}`.

`confidence` has the same 45 keys: `None` for human/uploader or not-read fields,
otherwise alignment confidence multiplied by recognition confidence (0–1). The result
also carries `template_version`, `engine_version`, `warnings`, `image` (page detection
info), `field_boxes` (canonical boxes/cells for the D14 overlay), `evidence` (per-cell
digits and confidences, checkbox ink ratios) and `timings_ms`.

Warnings are explicit rather than silent and field-scoped where applicable:
`page_frame_not_detected`, `page_orientation_suspect`, `page_orientation_unverified`,
`<field>_invalid`, `<field>_incomplete`, `<field>_ambiguous`, `digit_gap:<field>`,
`digit_count_below_minimum:<field>`, `digit_count_above_maximum:<field>`,
`digit_count_out_of_range:<field>` and `digit_low_confidence:<field>` and `handwriting_suggested:<field>`.
A feature-aligned photo reports `image.page.method = "feature_homography"` with no page
warning; its fields have confidence `< 0.75` so the backend adds `low_confidence_read`.

## Template

`models/template_mcb_v2.json` (version `v2-mcb-2026`, canonical 1000×1414 px) is the
default template for the supplied blank M CB pages 01 and 04. It defines 43 fields,
omits `branch` and `initial_deposit`, carries field-kind definitions for digit/date
cells and fixed-vocabulary checkbox groups, and references
`models/template_mcb_v2_reference.png` for orientation matching. Only blank pages
have been supplied, so cell calibration and real-form accuracy still await filled
samples and pages 02–03; synthetic v2 tests do not establish real-form accuracy.

`models/template_v1.json` (`v1-provisional`) remains available for legacy synthetic
fixtures and explicit provisional-template tests. Each template must reference a
canonical-size `reference_image`; `load_template` fails fast if it is missing,
undecodable or the wrong size.

## Digit model

`models/digit_mlp_v1.npz` is a 784–96–10 ReLU MLP (285 KB) evaluated with NumPy at
runtime. It was trained offline with `tools/train_digit_model.py` from MNIST (public
benchmark) plus 4,000 synthetic system-font glyphs (no customer data, no bank corpus,
no training in deployment). Saved metadata: MNIST test accuracy 0.9770 and
`font_pool_accuracy` 0.99975 — the latter is accuracy on the synthetic font pool used
during training, not a held-out real-handwriting/generalisation measure.
`DigitClassifier` only reads the artifact.

## Active models and registry (D50/D51)

`models/registry.json` is authoritative for the active digit, checkbox calibration and
handwriting artifacts. `pipeline.model_registry verify` checks every registered file
SHA-256 and active entry; `resolve_active_path(kind)` verifies and returns the active
artifact. Offline CLI:

```powershell
..\.venv\Scripts\python.exe -m pipeline.model_registry list
..\.venv\Scripts\python.exe -m pipeline.model_registry verify
..\.venv\Scripts\python.exe -m pipeline.model_registry register --kind handwriting --file models/candidate.npz --version v2
..\.venv\Scripts\python.exe -m pipeline.model_registry approve handwriting_candidate
..\.venv\Scripts\python.exe -m pipeline.model_registry rollback --kind handwriting
```

`tools/train_handwriting_model.py` trains the synthetic-font bootstrap and optionally
fine-tunes from an approved D50 export (`--pool approved.zip`). A real CTC or
PaddleOCR fine-tuned model exported to ONNX can be activated through the registry with
its vocabulary sidecar (the sidecar selects the `ink` 32px profile or the `paddleocr`
48px 3-channel profile); the optional `requirements-onnx.txt` provides `onnxruntime` for
that path (the default NumPy MLP needs nothing extra). It never runs at runtime
and never reads the D20 corpus. `tools/retrain_digit_model.py --export approved.zip`
writes a candidate digit `.npz` with a frozen form-grouped holdout;
`tools/calibrate_checkbox.py` writes a calibration candidate JSON. None promotes a model
automatically. Real handwriting accuracy and calibration remain unmeasured until
labelled production samples exist.

## Offline handwriting training (D18/D51, not runtime)

`training/` holds offline tools for a Colab T4 experiment: `prepare_recognition_dataset.py`
builds inference-consistent line crops from an administrator-approved D50 export (or a
labelled form manifest), `train_ctc_recognizer.py` trains a small CNN+BiLSTM+CTC
recognizer with form-grouped validation and CER (dropout, augmentation, warm-up + cosine LR, early stopping/resume and final beam-search validation), `finetune_paddleocr.py` scaffolds PaddleOCR English fine-tuning/ONNX export, and `metrics.py` holds the text metrics.
Nothing in `training/` is imported by the runtime. Datasets and checkpoints contain
customer text and must stay outside the repository; the D17/D20 corpus is never used for
training. See `training/README.md` and `training/colab_handwriting_training.ipynb`.

## Evaluation harness (D28)

`pipeline/evaluate.py` reads a JSONL manifest (`{"image": "...", "labels": {...}}`,
paths relative to the manifest) and reports **raw per-field accuracy** separately for:

- `field_box_detection` — page-frame/template alignment rate, method breakdown and mean confidence
- `digits` — every template `digit_cells` / `date_digits` / `integer_digits` field,
  plus provisional `nrc_township` / `nrc_serial`
- `checkbox_vocabulary` — every template `checkbox_group` field and its confusion
  table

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
..\.venv\Scripts\python.exe -m pytest -q --cov=pipeline --cov-report=term-missing --cov-fail-under=80
..\.venv\Scripts\ruff.exe check .
..\.venv\Scripts\python.exe -m pipeline path\to\form.png
..\.venv\Scripts\python.exe tools\synthetic_form.py --blank --output preview.png
..\.venv\Scripts\python.exe tools\train_digit_model.py --data-dir <mnist gz dir>
..\.venv\Scripts\python.exe tools\train_handwriting_model.py
..\.venv\Scripts\python.exe tools\retrain_digit_model.py --export approved.zip
..\.venv\Scripts\python.exe tools\calibrate_checkbox.py --export approved.zip
..\.venv\Scripts\python.exe -m pipeline.model_registry verify
```

The repository-wide gate runner is `..\.venv\Scripts\python.exe ..\scripts\qa.py`
(see `../docs/QA.md`).

Development tools live in `tools/` and are never imported by the runtime. The installed
Python 3.14.8 environment runs the stack (OpenCV/NumPy/Pillow), so the D30 Python 3.11
switch was not required.
