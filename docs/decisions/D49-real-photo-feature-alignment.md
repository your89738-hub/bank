# D49 — Local real-photo feature alignment fallback

**Date:** 2026-12-18
**Status:** Accepted
**Refines:** D18, D27, D28, D39, D46, D48

## Context

The product owner supplied filled phone photos of the real M CB form. These are real
customer-data samples: they were copied to a temporary directory outside the repository,
processed locally only, and deleted afterwards. No sample, derived image or extracted PII
was committed, logged or sent to any external service.

On both supplied photos the D46 page-frame/orientation path reported
`page_orientation_suspect` and withheld all machine values. The photos contain a desk /
keyboard background, perspective, rotation and cropped page edges, so contour-based page
detection and the 4-shift thumbnail orientation check cannot recover the canonical page.
A diagnostic local SIFT homography against the existing `v2-mcb-2026` blank reference image
aligned both photos strongly, but raw canonical reads still showed field-level
ambiguity/low confidence and narrow date-cell misreads. That diagnostic established a
geometry gap, not real-form accuracy (D28 remains unmeasured until the D20 corpus exists).

## Decision

1. **Fallback only when D46 alignment is unreliable.** `pipeline/preprocess.py` keeps the
   existing contour quad and 4-shift orientation path as the primary path. Only when that
   path emits an unreliable-page warning (`page_frame_not_detected`,
   `page_orientation_suspect` or `page_orientation_unverified`) and the template reference
   image is available does it attempt a local feature-homography fallback. Normal flat
   scans, rotations handled by D46 and all existing contracts behave unchanged.

2. **Local-only feature alignment.** The fallback uses OpenCV SIFT in-process (no external
   cloud AI API, no network call, no new service). It downscales the input for matching to
   at most 1400 px on the longest side, uses at most 5000 SIFT features on each side,
   nearest-neighbour descriptor matching with Lowe ratio test `0.75`, and RANSAC
   homography at 5 px reprojection error. It requires at least 24 good matches, at least
   40 RANSAC inliers, an inlier ratio of at least 0.25, and an invertible finite homography.
   The homography is scaled back to the original image resolution and the original image
   is warped to the canonical template with the existing `_warp` path.

3. **Plausibility guard against false alignment.** The projected canonical page corners
   must form a finite convex quadrilateral whose area is between 0.15× and 3.0× the input
   image area, with at least 50% of the projected page and 15% of the image overlapping
   the input frame. The illumination-normalized thumbnail correlation with the template
   reference must be at least 0.25. If SIFT is unavailable, no reliable matches/homography
   are found, or any check fails, the fallback returns `None` and the original D46
   detection, warp and warning are preserved — so the existing value-withholding fail-safe
   still applies.

4. **Output metadata and confidence.** A successful fallback reports
   `image.page.method = "feature_homography"` with projected corners, area ratio,
   `orientation_correlation`, and `orientation_shift = null`/`orientation_margin = null`.
   Alignment confidence ranges from `0.55` to a cap of `0.74` (formula
   `0.50 + 0.18 * min(1, inliers / 100) + 0.12 * clamp(correlation)` clamped to that range).
   Because `0.74` is below the D46 backend low-confidence threshold `0.75`, every field
   read through feature alignment is visibly marked `low_confidence_read` for human
   verification and remains editable in the existing verification screen. The output
   contract stays the same 45 D48 fields, D18 recognition boundary, evidence handling and
   field-scoped warnings; no new field or warning code is added.

5. **Tests and fixture boundary.** `tools/synthetic_form.py` gains a test-only
   `render_photo` fixture that simulates perspective, desk background, rotation, cropping
   and JPEG recompression from synthetic forms; it is never imported by the runtime. Tests
   cover perspective and rotated/cropped recovery via `feature_homography`, rejection of
   unrelated noise, preservation of D46 warnings on failure, and the backend engine adapter
   contract. Real supplied samples are used only in temporary local smoke checks, never as
   committed test fixtures.

## Consequences

- Real phone photos can now be geometrically aligned to the canonical `v2-mcb-2026`
  template locally, so machine-capable fields can be proposed instead of being withheld
  solely because the page frame/orientation is non-flat.
- Feature-aligned reads are deliberately capped below the low-confidence threshold so the
  operator sees the amber low-confidence warning and verifies every field; uncertain
  checkbox groups and digit fields still emit their existing field-scoped warnings and
  invalid/ambiguous values are still withheld.
- Local smoke checks on the two supplied photos returned `feature_homography` with no
  page-level warnings and several machine fields, with confidence below 0.75 and field
  warnings (including narrow date-cell issues). This is a geometry smoke check only; it
  is **not** an accuracy measurement and does not set the D28 threshold.
- Real-form accuracy remains unmeasured until the D20 200-form anonymised corpus is
  supplied and run through `pipeline/evaluate.py`. Synthetic photo tests and the two
  ad-hoc local samples do not substitute for that corpus.
- No change to engine version (`openflow-ai-0.6.0`), template version, backend schema,
  storage, audit, encryption, RPA or external-service constraints.
