# Models

Versioned local model artifacts and the single form template live here. The engine only
loads the active artifact for each kind after SHA-256 verification; runtime never trains
or edits the registry (A8, D18 as amended by D51, D50).

`registry.json` is the model registry for kinds `digit`, `checkbox` and `handwriting`.
Each entry records file, version, status (`active`/`candidate`/`shadow`/`archived`),
SHA-256 and metadata; approval/rollback history is appended by the offline CLI in
`pipeline/model_registry.py`.

An ONNX handwriting entry also carries `vocabulary_file` (and `vocabulary_sha256`).
`active_recognizer()` selects the ONNX CTC recognizer automatically when the active
handwriting file ends in `.onnx`; install the optional `requirements-onnx.txt`
(`onnxruntime`) only for that case. The default shipped model is the NumPy MLP. The
sidecar's optional `preprocess`/`channels`/`height`/`output` fields select the original
`ink` profile (32px, 1-channel, ink-positive) or the `paddleocr` profile (48px,
3-channel BGR normalised to `[-1, 1]`); models trained with `train_ctc_recognizer.py`
keep the `ink` defaults, while `finetune_paddleocr.py` writes the PaddleOCR profile.
The `paddleocr` profile accepts duplicate vocabulary entries because official PaddleOCR
dictionaries map repeated glyphs to separate output classes (D57). Since 2026-12-27
the active English-only handwriting model is `english_handwriting_line_v1.onnx` with
sidecar `english_handwriting_line_v1.onnx.vocab.json` (D57); `handwriting_line_v1.npz`
stays archived and can be restored with `rollback --kind handwriting`.

| File | Contents |
|------|----------|
| `template_v1.json` | Single form template `v1-provisional` (legacy/test fixture): canonical 1000x1414 page, printed page frame, required `reference_image` (`template_v1_preview.png`), field/cell boxes for the provisional layout. |
| `template_v1_preview.png` | Blank rendering of the provisional template from `tools/synthetic_form.py`. Required as orientation-matching reference (D46). |
| `template_mcb_v2.json` | Default real M CB pages 01/04 template `v2-mcb-2026` (D48): 43 fields, canonical 1000x1414, checkbox/date boxes and required `reference_image`. |
| `template_mcb_v2_reference.png` | Blank reference scan for the default template; used for orientation matching and D51 added-ink isolation. |
| `template_mcb_v4_reference.png` | Blank canonical reference (1000x1414) of page 04 ("Specimen Signature & Account Operation"), rendered from the supplied blank PDF (D55/D56 context). Annotation/visual reference only: no page-04 runtime template or field contract exists yet; the detected printed frame is x=46, y=254, 900x1109. |
| `digit_mlp_v1.npz` | Local digit classifier `digit-mlp-v1`: 784-96-10 ReLU MLP, float32 weights. Trained offline from MNIST + synthetic system-font glyphs; MNIST test accuracy 0.9770. |
| `checkbox_calibration_v1.json` | Checkbox ink threshold/scale calibration `checkbox-calibration-v1`; ships D46 defaults (threshold 0.03, scale 0.02) until measured labelled samples exist. |
| `handwriting_line_v1.npz` | Archived Burmese handwriting line recognizer `handwriting-line-v1`: 512-input (16x32 window) MLP with greedy collapse decoding over a Myanmar vocabulary. Bootstrapped offline from synthetic Myanmar system-font lines (Pillow without `raqm` shaping); **synthetic bootstrap only, not a real-handwriting accuracy claim**. Available for `rollback --kind handwriting`. |
| `english_handwriting_line_v1.onnx` | Active English-only handwriting line recognizer `paddleocr-en-rec-v1`: PaddleOCR PP-OCRv5 Latin mobile recognizer fine-tuned offline on public IAM word images (10 epochs) and exported to ONNX. Dynamic input `[N,3,48,W]`, output `[N,T,838]`; ONNX verify 200 val samples CER 0.1203 / exact 0.70; **bank-form and D20 accuracy not yet measured** (D57). |
| `english_handwriting_line_v1.onnx.vocab.json` | Runtime sidecar for `english_handwriting_line_v1.onnx`: 838 output classes, `preprocess: paddleocr` (48px, 3-channel BGR, `[-1,1]`, output auto), `max_width: 640`; official PaddleOCR Latin dictionary duplicate glyph entries are preserved (D57). |
| `registry.json` | Versioned active/candidate model registry with SHA-256 integrity and approval/rollback history (D51/D57). |

## Checksums (SHA-256)

| File | SHA-256 |
|------|---------|
| `template_v1.json` | `447b45bd86860ad1bed1626c08561faf8e16a6cb345cf77276bf007b18e528e5` |
| `template_v1_preview.png` | `afdff2e14381806ca0775c14174e8ea61e577941ea9a0e5b7110389bc097aeef` |
| `template_mcb_v2.json` | `1ade91f3714a681a58471ec3e77b5f9ab58699190628e5fe41fe4035f041c59f` |
| `template_mcb_v2_reference.png` | `e8d95a14f8aebbe6e862eb095399dfe92e0ea4f383c79f6bcb8c5102f89486c8` |
| `template_mcb_v4_reference.png` | `3cae608bf8a439d64506de6926cef8afb561ed690226c87dd469af93ae9c2213` |
| `digit_mlp_v1.npz` | `defc2c3723576c2cced81573c4c1c89b7b38c64aff599cfb772eb75bebd65836` |
| `checkbox_calibration_v1.json` | `d881fc21c23c5772bd640152dadb8125514f15ad5b7f5e64413f8a50b334af72` |
| `handwriting_line_v1.npz` | `225357bcba547ddaac27fbdc82a163e5bf75d9647a5654470ca748c949679fd7` |
| `english_handwriting_line_v1.onnx` | `cdabdab31d501d2ba411d7bf86d273cbccfb46616ca5f8d6bb946ad02070febb` |
| `english_handwriting_line_v1.onnx.vocab.json` | `3e9b9343fbb9df13aa9742b4c2a6db4a92c68d5b8e0b407ac23c67eeab922d6f` |
| `registry.json` | `8fb99c545565a1bd226f5a115681ac3b6558e6b4e88a3f9bd9695bad9fd628e5` |

Verify the active registry after any model/template change:

```powershell
# from ai-engine/
..\.venv\Scripts\python.exe -m pipeline.model_registry verify
..\.venv\Scripts\python.exe -m pipeline.model_registry list
```

Regenerate checksums if any artifact changes, update `registry.json` through the CLI
(`register`/`approve`/`rollback`), and keep this table in step.

**Template status.** `v1-provisional` remains for legacy synthetic fixtures; the
default is `v2-mcb-2026` from the supplied blank M CB pages 01 and 04. Filled anonymised
samples and pages 02-03 are still required to calibrate cells and measure real-form
accuracy (D20/D28); synthetic tests do not establish real-form accuracy.

**Model provenance.** `digit_mlp_v1.npz` is produced by `tools/train_digit_model.py`
(offline, not shipped runtime) from public MNIST plus synthetic system-font glyphs.
`handwriting_line_v1.npz` is produced by `tools/train_handwriting_model.py` from
synthetic lines rendered with installed Myanmar fonts (Pillow `raqm=False`) and can be
fine-tuned from an administrator-approved D50 export ZIP; it never uses the D17/D20
evaluation corpus. `english_handwriting_line_v1.onnx` is exported offline (PaddleOCR
v3.8.0 / PaddlePaddle 3.3.1 / Paddle2ONNX 2.0.2rc3) from a PaddleOCR PP-OCRv5 Latin
mobile recognizer fine-tuned on the public IAM words corpus (44,564 words, 67 writers,
writer-grouped split, 10 epochs) and checked by `finetune_paddleocr.py verify`; it
contains no customer data and never trains on D20. `checkbox_calibration_v1.json` is
produced by `tools/calibrate_checkbox.py` and keeps D46 defaults until measured
samples exist.
No customer data, real filled sample or evaluation-corpus image is committed here. The
deployed engine only loads artifacts; there is no training code path at runtime.

**Accuracy meaning.** Digit `test_accuracy = 0.9770` is the MNIST test-split result; its
`font_pool_accuracy = 0.99975` is in-sample synthetic font-pool accuracy, not real-form
generalisation. Handwriting `window_accuracy` is synthetic bootstrap accuracy on the
synthetic glyph/window renderer, not Burmese handwriting accuracy. Real handwriting,
scan and form accuracy must be measured locally on labelled production samples and the
D20 200-form corpus (D28) when available; none of these synthetic figures sets D28.
