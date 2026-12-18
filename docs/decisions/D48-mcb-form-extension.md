# D48 — M CB form field extension (pages 01–04)

**Date:** 2026-12-18
**Status:** Accepted
**Related:** D10, D13, D16, D18, D27, D28, D32, D34, D39–D47

## Context

The product owner supplied blank scans of the bank's real M CB individual account-opening
form (pages 01 and 04). The real printed form has far more fields than the provisional
eight-field layout: account type choices, currency, product, personal details, contact
details, employment and income, minor details, nominee, and two introducers. It also has
no initial-deposit cell page and no separate NRC digit cells.

D10 originally fixed an eight-field customer list while the printed form was unknown.
D48 extends that contract to the complete M CB form without removing any D10 field and
without changing the D18 boundary: only digits, checkboxes and a fixed vocabulary are
machine-read; free text remains human-entered.

The supplied files are **blank** pages. No filled real form or anonymised 200-form corpus
(D20) has been measured, so real-form extraction accuracy remains unverified and D28
remains unset. Synthetic tests for the v2 template do not constitute real-form accuracy.

## Decision

1. **Field contract — 45 keys.** `customers` and `extracted_data` carry the following
   ordered keys (the original eight D10 keys first):

   `full_name`, `nrc_number`, `date_of_birth`, `phone_number`, `address`, `branch`,
   `account_type`, `initial_deposit`, `form_date`, `currency`, `product_name`,
   `account_type_2`, `account_type_3`, `father_name`, `gender`, `marital_status`,
   `nationality`, `email`, `passport_number`, `passport_expiry_place`,
   `visa_expiry_date`, `education`, `permanent_address`, `occupation`, `sector`,
   `company_name`, `designation`, `source_of_income`, `estimated_annual_income`,
   `minor_name`, `minor_nrc`, `minor_date_of_birth`, `minor_relationship`,
   `nominee_name`, `nominee_account_number`, `nominee_nrc`, `nominee_mobile`,
   `nominee_address`, `nominee_relationship`, `introducer_name`, `introducer_nrc`,
   `introducer_account_number`, `introducer_2_name`, `introducer_2_nrc`,
   `introducer_2_account_number`.

   The 14 machine-read fields are `date_of_birth`, `form_date`, `account_type`,
   `account_type_2`, `account_type_3`, `currency`, `gender`, `marital_status`,
   `nationality`, `education`, `occupation`, `source_of_income`,
   `estimated_annual_income` and `minor_date_of_birth`. Everything else is manual or
   uploader-owned. `phone_number` and `initial_deposit` are also machine-capable only for
   the legacy `v1-provisional` template, where they are digit fields; on the real M CB
   template `phone_number` is manual and `initial_deposit` is optional and absent from
   the printed page.

2. **Closed vocabularies.**

   - `AccountType` (also used for account types 2 and 3): `Savings`, `Current`, `Call`.
   - `Currency`: `MMK`, `FCY`.
   - `Gender`: `Male`, `Female`.
   - `MaritalStatus`: `Single`, `Married`, `Other`.
   - `Nationality`: `Myanmar`, `Other`.
   - `Education`: `Undergraduate`, `Graduate`, `Post Graduate`, `Other`.
   - `Occupation`: `Employed`, `Self-employed`, `Student`, `Business Person`, `Retired`,
     `Government Service`, `Dependent/Housewife`, `Other` (the printed form groups
     Dependent/Housewife as one circle).
   - `SourceOfIncome`: `Salary`, `Commission`, `Sale of Asset`, `Investment`, `Other`.
   - `EstimatedAnnualIncome`: `<1 Mil`, `1-5 Mil`, `5-10 Mil`, `10-25 Mil`, `> 25 Mil`.

3. **Real template.** `ai-engine/models/template_mcb_v2.json` (version `v2-mcb-2026`,
   canonical 1000×1414) defines the 43 fields present on the supplied pages, their
   page-frame box, checkbox option boxes and date cells, with a blank reference image
   `template_mcb_v2_reference.png` for orientation checks (D46). It is the default
   template. `template_v1.json` (`v1-provisional`) remains available for the provisional
   layout and old synthetic fixtures. The real template omits `branch` and
   `initial_deposit`; `nrc_digits` is emitted as `{township: null, serial: null}` and
   `nrc_number` remains human-entered because the real page has no isolated NRC digit
   cell layout.

4. **Engine.** Extraction iterates template fields generically by kind instead of
   hard-coding the eight-field layout. It emits all 45 keys and confidences, supports
   date and integer digit fields and every checkbox group in the fixed vocabulary,
   preserves D46 withholding/evidence behaviour, and emits field-scoped warnings
   (`<field>_invalid`, `<field>_incomplete`, `<field>_ambiguous`, `digit_gap:<field>`,
   `digit_low_confidence:<field>`, `digit_count_*:<field>`). Preprocessing keeps the
   low-contrast page-frame fallback needed by the blank real scan. Synthetic rendering
   defaults to the provisional template so existing synthetic tests remain explicit
   fixtures; real-template synthetic tests pass the v2 template explicitly.

5. **Backend contract.** The engine payload still has exactly the 45 field and confidence
   keys. Provisional templates may return machine values for `phone_number` and
   `initial_deposit`; other templates must leave them `None`. Machine confidence is
   accepted only on machine-capable fields (plus `nrc_number` for NRC digit groups);
   confidence for human-owned fields is rejected. Validation assembles `branch` from the
   uploader (D13), requires `full_name`, `nrc_number`, `phone_number`, `address`,
   `date_of_birth` and `account_type` for a passing draft, and treats `initial_deposit`
   and all 37 extended fields as optional. Missing real-template NRC digit groups do not
   produce noisy NRC warnings. On the real template a blank phone is reported as human
   entry required; on the provisional template it remains a machine-read field.

6. **Privacy and persistence.** Every PII/customer-data string field beyond the
   branch/enum/deposit aggregate is encrypted at rest through the existing field-bound
   cipher helpers and decrypted on read; `branch` stays plaintext because it is queried
   and aggregated. Draft and customer payloads, verification change logs, masking for
   non-owners/admin list views, reports, fakes and the idempotent legacy re-encryption
   script use the shared field metadata. Reports count only machine-capable fields in
   the Extraction Accuracy proxy and continue to state that this is not the D28 corpus
   measurement.

7. **UI.** The verification screen and customer detail present all 45 fields in grouped
   M CB sections (original identity/account fields, personal/contact, employment/income,
   minor, nominee, introducers). Machine fields use fixed-vocabulary selects (including
   `Call`), `phone_number` is editable text on the real template but remains editable
   everywhere, `initial_deposit` is optional, and optional fields may be left blank.
   Per-field confidence, validation issues, low-confidence highlighting, masked rows and
   E2E mocks cover the extended shape.

## Consequences

- Existing provisional fixtures continue to exercise the old machine layout through the
  explicit `v1-provisional` template; the default engine template is now the supplied M
  CB blank form (`v2-mcb-2026`).
- The API and UI shape expands from 8 to 45 fields; older clients/tests asserting exact
  eight-key payloads must be updated. The original eight keys keep their names and order.
- Filled anonymised real samples (5–10) and pages 02–03 are still required to calibrate
  checkbox/date cells and measure slot-level accuracy. No claim of real-form accuracy or
  D28 threshold is made until the D20 corpus is measured.
