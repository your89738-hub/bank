# Models

Field-box definitions for the single form template (D27) live here, versioned with the
template. Small local models or rule tables may also live here.

No handwritten-script model is trained or shipped (D18). The runtime never trains.

| File | Contents |
|------|----------|
| `template_v1.json` | Single form template `v1-provisional`: canonical 1000×1414 page, printed page frame, required `reference_image` (`template_v1_preview.png`), field/cell boxes for `full_name`, `nrc_township` (2 cells), `nrc_serial` (6 cells), `date_of_birth` (8 DDMMYYYY cells), `phone_number` (11 cells), `address`, `account_type` (Savings/Current checkbox boxes), `initial_deposit` (10 cells), plus renderer-only decoration. |
| `template_v1_preview.png` | Blank rendering of the provisional template from `tools/synthetic_form.py`. Required at load time as the orientation-matching reference image (D46); it is also the layout preview. Must stay at the canonical 1000×1414 size. |
| `digit_mlp_v1.npz` | Local digit classifier `digit-mlp-v1`: 784–96–10 ReLU MLP, float32 weights. Trained offline from MNIST + 4,000 synthetic system-font glyphs; MNIST test accuracy 0.9770. Runtime inference uses NumPy only. |

## Checksums (SHA-256)

| File | SHA-256 |
|------|---------|
| `template_v1.json` | `447b45bd86860ad1bed1626c08561faf8e16a6cb345cf77276bf007b18e528e5` |
| `template_v1_preview.png` | `afdff2e14381806ca0775c14174e8ea61e577941ea9a0e5b7110389bc097aeef` |
| `digit_mlp_v1.npz` | `defc2c3723576c2cced81573c4c1c89b7b38c64aff599cfb772eb75bebd65836` |

Regenerate the checksums if any of these files changes, and keep the template JSON,
preview image and `template_version` in step.

**Template status.** `v1-provisional` is provisional because the bank's real printed form
scan has not been supplied to the repository. Calibrating to the real form ships a new
template JSON, version string and canonical-size reference image (`template_version` is
stored with each extraction). `load_template` rejects a template whose
`reference_image` is missing, undecodable or not the canonical size, because
orientation matching is a required trust control (D46).

**Model provenance.** `digit_mlp_v1.npz` is produced by `tools/train_digit_model.py`
(offline, not shipped runtime). Training data is public MNIST plus synthetic glyphs
rendered from system fonts; it contains no customer data and none of the anonymised
evaluation corpus (D17/D20/D26), which is reserved for evaluation only. The deployed
engine only loads the `.npz`; there is no training code path at runtime (D18).

**Accuracy meaning.** `test_accuracy = 0.9770` is the MNIST test-split result. The
saved `font_pool_accuracy = 0.99975` is accuracy on the synthetic system-font glyphs
drawn from the same font pool used for training; it is an in-sample/training-pool
figure, not held-out generalisation and not a real-bank-form accuracy claim. Real
handwriting/scan accuracy must be measured with the D20 200-form corpus via
`pipeline/evaluate.py` (D28) once the real template is calibrated.
