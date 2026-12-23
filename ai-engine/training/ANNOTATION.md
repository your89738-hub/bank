# Roboflow annotation guide (M CB form)

Class names come from the runtime contract and must match exactly. The ready-to-use
lists live beside this file:

- `roboflow_classes.txt` - the 43 classes on the page (one per line, template order).
- `roboflow_classes.json` - each class with its kind, allowed checkbox options and
  whether it can carry a handwriting suggestion (`handwriting_capable`).

The canonical 45-field contract also has `branch` (taken from the uploader's profile,
never annotated) and `initial_deposit` (not on the real M CB template). Do not annotate
those two.

## Two annotation jobs

**Detection (boxes).** All 43 classes. One box per field, tight around the handwritten
area (not the printed label). Checkbox groups get **one box around the whole group**, not
one per option. Dates get a box around the digit cells.

**Recognition (text).** Only the 15 handwriting classes below. Every box needs the exact
Myanmar text a human verified. A YOLO export has no text, so keep a JSONL manifest:

```json
{"image": "train/images/001.png", "labels": {"full_name": "ဦးဘ", "address": "ရန်ကုန်"}}
```

## Handwriting classes (15, recognition priority)

`full_name`, `address`, `father_name`, `product_name`, `permanent_address`, `sector`,
`company_name`, `designation`, `minor_name`, `minor_relationship`, `nominee_name`,
`nominee_address`, `nominee_relationship`, `introducer_name`, `introducer_2_name`

- Box the complete handwritten content, including all lines of a multi-line field.
- Transcribe exactly what is written: same characters, spelling and digits. Never
  translate, normalise or guess.
- If a box is unreadable, leave it out of the manifest rather than inventing text.
- Keep train/validation/test split by form (Roboflow random split leaks one form across
  both sides; use `--regroup` when importing or group forms before upload).

## Machine-read classes (14, detection only)

Date digits: `date_of_birth`, `form_date`, `minor_date_of_birth`.

Checkbox groups: `account_type`, `account_type_2`, `account_type_3`, `currency`,
`gender`, `marital_status`, `nationality`, `education`, `occupation`,
`source_of_income`, `estimated_annual_income`.

- For checkbox groups draw one box around all options of the group.
- Do not invent sub-classes per option; the runtime uses the template option boxes.
- These fields are read by the local engine, not by the handwriting CTC model.

## Other manual classes (detection, no handwriting training)

`nrc_number`, `phone_number`, `email`, `passport_number`, `passport_expiry_place`,
`visa_expiry_date`, `minor_nrc`, `nominee_account_number`, `nominee_nrc`,
`nominee_mobile`, `introducer_nrc`, `introducer_account_number`, `introducer_2_nrc`,
`introducer_2_account_number`

They are not in the D51 handwriting list, so the recognition importer skips them. They
remain useful for detection and future models.

## Export and import

1. Roboflow -> Version -> Export -> **YOLOv8/YOLO**.
2. Colab (from `ai-engine/`):

```bash
python training/import_roboflow_yolo.py \
  --export /content/roboflow-export \
  --transcriptions /content/manifest.jsonl \
  --output /content/handwriting \
  --regroup --form-pattern "^(FORM\\d+)"
```

## Privacy

Roboflow is an offline annotation tool; the deployed runtime stays local (D54).
Uploading real forms needs the bank's authorisation and data-processing terms. Never
upload or train on the D17/D20 evaluation corpus. Exports, manifests, crops and
checkpoints contain customer text: keep them outside the repository, protect them and
delete them after training.
