# D55 — Multi-page form uploads (one record, several scans)

**Date:** 2026-12-23
**Status:** Accepted
**Refines:** D11, D14, D31, D38, D40, D48, D50
**Related:** §4.3, §5 step 1, §6 `bank_forms`

## Context

The real M CB account-opening form spans several printed pages (page 01 carries the
customer fields; page 04 carries specimen signatures, co-applicant and bank-use fields).
The product owner wants two scans to belong to **one form record** instead of appearing
as two unrelated uploads. Until now `POST /api/forms` accepted exactly one image and
created one `bank_forms` row with one blob.

Pages 02–03 have not been supplied, and no template exists for page 04, so machine
extraction of those pages is not reliable. The page 01 scan stays the extraction input;
the other page is a human reference in the detail/verification view.

## Decision

1. **Embedded page list.** A `bank_forms` document keeps the primary page in its
   existing top-level fields (`object_key`, `sha256`, `content_type`, `size_bytes`,
   `original_filename`) and stores additional pages in an embedded `pages` array with
   the same reference fields plus `created_at`. No new collection or index is needed
   (D31 conventions still apply; soft delete keeps every blob).
2. **Append endpoint, owner only.** `POST /api/forms/{form_id}/pages?filename=...`
   takes the raw image body (same sniffing and 25 MB cap as upload, D38). Only the
   uploader may add pages (another General User gets 404, an administrator 403); the
   form must still be `draft`. A form holds at most **4 pages** including the primary.
   The same bytes cannot appear twice in one form. Each append is audited as `upload`
   with `operation: append_page` and non-PII detail (page index/count, sha256, size);
   filenames are never audited.
3. **Page reads.** `GET /api/forms/{form_id}/pages/{page_index}/file` streams page 0
   (primary) or an attached page, with the existing owner/admin scope, `no-store` and
   inline disposition. The existing `GET /api/forms/{form_id}/file` remains an alias
   for page 0, so extraction (D40) and older clients are unchanged.
4. **Extraction stays on the primary page.** `ExtractionService` reads page 0 only.
   Attached pages are reference material for the human reviewer; the template for
   page 04 is not calibrated and pages 02–03 are missing. Extracting every page would
   need new templates and a field-merge decision.
5. **Frontend.** The upload input accepts several images: the first file creates the
   form (with the consent choice) and the rest are appended in order. The preview lists
   page tabs and can download each page; the owner can add another page from the
   preview while the form is a draft. Page order matters: **upload page 01 first**,
   because the primary page is the extraction input.
6. **Privacy.** Page metadata (index, filename, type, size) is returned in the form row;
   storage keys stay server-side. Scans remain protected by the storage controls and
   §4.3; list/detail masking and owner scoping are unchanged (D11, D35).

## Consequences

- One `bank_forms` row now represents the whole multi-page form; the list shows it once
  and the detail view can show every attached page.
- Wrong page order makes page 04 the primary extraction input; the UI instructs page 01
  first, and the user can delete and re-upload if needed. A future page-role/selector
  feature can remove that limitation.
- No schema migration is required: legacy rows without `pages` behave as one-page forms.
- Page 04 fields (signatures, photos, staff fields) remain outside the 45-field contract
  until a new decision extends it.
