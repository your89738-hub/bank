# D46 — Extraction precision and trust fail-safes

**Date:** 2026-12-17
**Status:** Accepted
**Refines:** D18, D27, D28, D39, D40, D41

## Context

A focused audit of the local extraction engine and its draft/verification path found
conditions where a scan could produce a plausible-looking but wrong draft, or where the
engine and UI gave no clear signal that a read was unsafe:

- A 1 px printed cell-border fragment touching a cell ROI edge could merge with a digit
  and change its bounding box (misreads reproduced on synthetic seeds 34/75/233).
- A printed checkbox/cell outline a few pixels inside the ROI was not removed as a
  border line, so a blank box could look marked.
- Shadows/vignettes broke the Otsu page-frame contour; a larger outer rectangle
  (scanner bed, folder edge) could outrank the inner printed form frame; and a correctly
  framed but 90°/180°/270°-rotated scan was warped to the template with no orientation
  check.
- A digit field with an internal blank cell (gap) returned a shorter value instead of
  no value; low per-cell confidence was hidden behind a field-level average; and an
  unreliable page warp still returned machine values.
- The backend treated `page_frame_not_detected` as a warning, and the UI showed all
  confidences in the same style.

The audit used synthetic scans only. No real bank form scan or 200-form corpus (D20/D28)
is available yet, so this record changes the behaviour and the safety contract, not the
measured accuracy claim.

## Decision

The engine version stays `openflow-ai-0.6.0` and the template stays `v1-provisional`:
the output contract and template coordinates are unchanged, while the following
behaviour is hardened.

### Engine — segmentation and page alignment

- **Border-sliver removal.** Any component touching the ROI border whose width
  `<= max(3, round(0.08 * width))` or height `<= max(3, round(0.08 * height))` is
  discarded. Long thin border lines are still removed as before.
- **Hollow rectangular frame removal.** A large hollow component (`width >= 0.75 * ROI
  width`, `height >= 0.75 * ROI height`, `area < 0.30 * width * height`) is discarded
  wherever it sits in the ROI, but only when all four bbox corner patches contain
  component pixels. A large handwritten `0` has empty bbox corners and is kept.
- **Illumination-normalized page detection.** Page-frame candidates are generated from
  an illumination-flattened Otsu mask and Canny edges, with `RETR_LIST` so an inner
  frame is not hidden by an enclosing rectangle. Quads must cover at least 20% of the
  image area and 45% in each axis. Candidates are ranked by
  `polygon_area * exp(-12 * aspect_error)`, where aspect is computed from average
  opposite side lengths and the aspect error tolerates 90° rotation:
  `min(|ln(aspect / frame_aspect)|, |ln(aspect * frame_aspect)|)`. This prefers the
  inner printed frame over a larger outer rectangle.
- **Reference-image orientation matching.** A template must declare `reference_image`
  (path relative to the template JSON). `load_template` requires the file to exist, be
  decodable, and match the canonical dimensions exactly. For a detected quad, four
  cyclic corner-shift warps are compared with the reference as illumination-normalized
  100×141 thumbnails (zero-mean, unit-norm). The best shift is selected when correlation
  is at least `0.55` and beats the runner-up by at least `0.15`; otherwise the page is
  flagged `page_orientation_suspect`. If the reference cannot be used, the page is
  flagged `page_orientation_unverified`. `page.detection` now also reports
  `orientation_shift`, `orientation_correlation` and `orientation_margin` (`None` for
  fallback alignment).
- **Fallback unchanged.** When no quad is found the ink-bbox/full-frame fallback is used
  with `page_frame_not_detected`.

### Engine — value trust fail-safes

- **Digit confidence margin.** Each cell records its top-2 probability margin in
  evidence. A field emits `digit_low_confidence:<field>` when any non-empty cell has
  confidence `< 0.80` or margin `< 0.20` (thresholds `LOW_CELL_CONFIDENCE` /
  `LOW_CELL_MARGIN`).
- **Gap suppression.** If a phone number, initial deposit or NRC digit group has an
  internal blank cell (`reading.gap`), no value, NRC group or confidence is returned for
  it; `digit_gap:<field>` and evidence are still recorded.
- **Unreliable-page suppression.** When page warnings include
  `page_frame_not_detected`, `page_orientation_suspect` or
  `page_orientation_unverified`, the engine withholds all machine values, NRC digit
  groups and confidences. Evidence is still produced for diagnostics, but the backend
  never stores or audits it (D40).

### Backend — validation and issues

- `page_frame_not_detected`, `page_orientation_suspect` and
  `page_orientation_unverified` map to form-level (`field: null`) `ERROR` issues with
  matching codes; their messages state that machine values were withheld.
- `digit_low_confidence:<field>` maps to the field (`nrc_township`/`nrc_serial` →
  `nrc_number`) with code `low_confidence_read`, severity `WARNING`, and a message
  asking the user to verify against the scan.
- Independently of engine warnings, the backend adds `low_confidence_read` (warning)
  when a present machine field has confidence `< 0.75`, and for `nrc_number` when any
  NRC digit group is present and NRC confidence `< 0.75`. Absent values are ignored.
  Issues are deduplicated by `(field, code, severity)`.
- Low confidence does not block approval by itself: human verification remains the
  mandatory control (D18/D41). Page-level alignment failures are errors and keep
  `validation.passed` false.

### Frontend — visible low-confidence warnings

- Draft and verification views mark any field with confidence `< 0.75` or a
  `low_confidence_read` issue: the confidence badge switches to an amber `.low` style
  with a "verify against the scan" title, and the field row gets a `low-confidence`
  highlight. No inline styles are used (D45 CSP).
- In the verification form, the machine-read date-of-birth hint also states when the
  read was low confidence.

## Consequences

- **Trusted behaviour is now fail-safe:** a missing/unreliable page frame, unverified
  orientation, digit gap, or low-confidence read produces no silent plausible value or
  an explicit visible warning/error. The operator must compare against the scan and
  enter/correct values.
- **Template delivery changes:** a new template version must ship with a canonical-size
  reference image (e.g. the calibrated blank form or its clean scan) and the
  `reference_image` key; loading fails fast otherwise. Calibrating the template to the
  bank's real printed form still regenerates both the JSON and the reference image.
- **Not yet evidenced:** thresholds were tuned and verified on synthetic forms (300
  clean synthetic scans had 0 misreads; 0/90/180/270° rotations, shadow/vignette,
  nested outer frame, inset checkbox outlines, gaps, low-confidence stub classifier and
  unreliable-page suppression were exercised). Real scanner noise, paper/ink variation,
  Burmese handwriting and the bank's actual form layout are not covered by those
  checks. The D20 200-form corpus measurement (D28) remains pending, and no real-form
  accuracy is claimed until it is run and recorded.
- **Tests:** `ai-engine/tests/test_{preprocess,digits,checkbox,extract,template}.py`,
  `backend/tests/test_extraction_{validation,api}.py`, and
  `frontend/e2e/uploads.spec.ts` cover the new checks. Model and template hashes are
  listed in `ai-engine/models/README.md`.
