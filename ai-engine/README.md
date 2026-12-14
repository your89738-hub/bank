# AI engine — structured field extraction

Implements the local pipeline of §5 under three binding decisions:

- **D18** — no Burmese handwriting model. Only digits, checkboxes and a fixed
  vocabulary are recognised; full name and address are entered or corrected by the user.
- **D27** — one printed form template for all four branches. Field boxes are defined
  once and versioned with that template.
- **D28** — the accuracy threshold is measured in Phase 1.5, not guessed.

## Phase 1 scope

Package skeleton and dependency pinning only. Extraction code is Phase 6.

## Layout

```
pipeline/   preprocessing, field-box detection, digit/checkbox recognition
models/     field-box definitions and small local models, versioned with the template
tests/      evaluation and regression tests against the 200-form corpus (D20)
```

## Boundaries

- No external Cloud AI APIs (§8).
- No training in the deployed system (D18).
- The engine returns field values with per-field confidence; it never writes to
  MongoDB and never calls RPA.
