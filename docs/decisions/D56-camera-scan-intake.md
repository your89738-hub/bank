# D56 — Camera-only scan intake in the browser UI

**Date:** 2026-12-23
**Status:** Accepted
**Refines:** D38 (form upload), D49 (photo alignment), D55 (multi-page forms)
**Related:** §4.3, §5 step 1

## Context

The product owner asked to remove the file picker/drag-and-drop from the Uploads page
and scan directly instead. Browsers cannot operate USB/TWAIN/WIA or network scanners;
the only direct capture a browser supports is a camera (`getUserMedia`). The backend
upload API already accepts raw image bytes, so no server contract changes are needed.

## Decision

1. **Camera capture replaces the file picker in the UI.** The Uploads page offers
   "Scan with camera"; a modal shows the live `getUserMedia` preview (rear camera
   preferred through `facingMode: environment`), lets the user capture one or more
   pages, review the count, retake the last capture, and upload only on confirmation.
   The drag-and-drop zone and `<input type="file">` are removed from the page.
2. **Multi-page flow stays D55.** The first captured page is the primary page; further
   captures are appended to the same form through the existing page endpoint. From a
   draft preview the owner can reopen the camera with "Add page".
3. **Backend unchanged.** `POST /api/forms` and `POST /api/forms/{form_id}/pages`
   still accept raw image bytes with the same 25 MB cap and sniffing, so a future
   local scanner bridge or another authorised client can post scans without the UI.
4. **In-memory only.** Captured frames are PNG `File` objects held in component state
   until upload; nothing is written to browser storage. The camera stream is stopped
   when the modal closes. No frame is sent anywhere except the configured backend API.
5. **Permission and transport.** Camera access needs HTTPS (or localhost) and the
   user's permission; denial shows a clear error and uploads nothing.

## Consequences

- Phone/tablet/webcam capture works, but a branch with a flatbed or network scanner
  cannot scan "directly" from the web app: it would need a local bridge application
  (for example a small Windows/Linux helper using WIA/SANE that posts to the API). That
  is a separate future deliverable.
- Webcam/phone quality and lighting affect extraction; D46/D49 alignment fail-safes
  still apply and human verification remains mandatory.
- The browser E2E tests use a synthetic canvas camera stream, not real hardware;
  real camera behaviour is verified manually.
