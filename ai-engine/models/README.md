# Models

Field-box definitions for the single form template (D27) live here, versioned with the
template. Small local models or rule tables may also live here.

No handwritten-script model is trained or shipped (D18). The runtime never trains.

| File | Contents |
|------|----------|
| `template_v1.json` | Single form template `v1-provisional`: canonical 1000×1414 page, printed page frame, field/cell boxes for `full_name`, `nrc_township` (2 cells), `nrc_serial` (6 cells), `date_of_birth` (8 DDMMYYYY cells), `phone_number` (11 cells), `address`, `account_type` (Savings/Current checkbox boxes), `initial_deposit` (10 cells), plus renderer-only decoration. |
| `template_v1_preview.png` | Blank rendering of the provisional template from `tools/synthetic_form.py` for layout review only. |
| `digit_mlp_v1.npz` | Local digit classifier `digit-mlp-v1`: 784–96–10 ReLU MLP, float32 weights. Trained offline from MNIST + 4,000 synthetic system-font glyphs; MNIST test accuracy 0.9770, font pool accuracy 0.9998. Runtime inference uses NumPy only. |

**Template status.** `v1-provisional` is provisional because the bank's real printed form
scan has not been supplied to the repository. Calibrating to the real form ships a new
template JSON and version string (`template_version` is stored with each extraction).

**Model provenance.** `digit_mlp_v1.npz` is produced by `tools/train_digit_model.py`
(offline, not shipped runtime). Training data is public MNIST plus synthetic glyphs
rendered from system fonts; it contains no customer data and none of the anonymised
evaluation corpus (D17/D20/D26), which is reserved for evaluation only. The deployed
engine only loads the `.npz`; there is no training code path at runtime (D18).
