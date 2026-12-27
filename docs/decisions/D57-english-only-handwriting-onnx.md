# D57 — English-only handwriting ONNX model and production packaging

**Date:** 2026-12-27
**Status:** Accepted and active (2026-12-27); `english_handwriting_line_v1` approved as
the active `handwriting` model, previous `handwriting_line_v1` archived for rollback
**Amends:** D51 (handwriting suggestion model and registry)
**Related:** D6, D18, D20, D28, D50, D54

## Context

The local handwriting recognizer (D51) shipped as a synthetic Myanmar NumPy MLP
(`handwriting_line_v1.npz`). For English-only production use, an offline fine-tuned
PaddleOCR PP-OCRv5 Latin mobile recognizer was trained on the public IAM words corpus
(44,564 words from 67 writers, writer-grouped split, 10 epochs on a T4), exported to
ONNX and verified with the runtime `OnnxHandwritingRecognizer`. The product owner
confirmed that production forms are English-only, so the single active `handwriting`
model kind can be replaced without a mixed-script routing feature.

Offline evaluation available at decision time:

- PaddleOCR eval subset (1,000 held-out writer-grouped IAM word samples): `acc = 0.754`,
  `norm_edit_dis = 0.9065` (CER ≈ 0.0935).
- Runtime ONNX verify (200 validation samples, PaddleOCR preprocessing and greedy CTC
  decode): **CER = 0.1203, exact = 0.70, classes = 838**.
- Full validation-split ONNX CER/exact, real bank-form accuracy and D20 corpus
  evaluation are still pending; no accuracy claim is made for real bank forms.

## Decision

1. **English-only handwriting model.** Production uses one active `handwriting` model,
   trained for Latin/English handwriting. Selecting an English ONNX model replaces the
   Myanmar NumPy MLP; this is acceptable only while production forms are English-only.
   Mixed Myanmar/English forms would require a separate language-routing decision.
2. **PaddleOCR ONNX profile in the runtime sidecar.** The vocabulary JSON sidecar may
   declare `preprocess: "paddleocr"` with `height: 48`, `channels: 3`, `output: "auto"`
   (logits or probabilities), and a `max_width` cap (640 for this model). The runtime
   resizes the line to height 48, converts to 3-channel BGR and normalises to
   `[-1, 1]`; the existing `ink` 32px profile remains the default and unchanged.
   Official PaddleOCR Latin dictionary files contain duplicate characters as separate
   output classes (838 total entries, 774 unique), so duplicate vocabulary entries are
   accepted only for the `paddleocr` profile; the `ink` profile still rejects them.
3. **Export and model provenance.** The exported ONNX graph is produced offline with
   PaddleOCR v3.8.0, PaddlePaddle 3.3.1 and the PaddleX Paddle2ONNX plugin 2.0.2rc3.
   Because Paddle2ONNX rejected Paddle 3.3's `linear_v2` PIR operator, export substitutes
   `nn.Linear` with `matmul + add` before tracing; the resulting graph uses only
   supported operators and has dynamic batch/width input `[N, 3, 48, W]` and output
   `[N, T, 838]`. No customer data, D20 corpus image or training output is committed.
4. **Registry-only activation and rollback.** The ONNX model and vocabulary sidecar are
   committed in `ai-engine/models/` and registered/approved as `handwriting` model
   `english_handwriting_line_v1` (version `paddleocr-en-rec-v1`); model SHA-256
   `cdabdab31d501d2ba411d7bf86d273cbccfb46616ca5f8d6bb946ad02070febb`, vocabulary SHA-256
   `3e9b9343fbb9df13aa9742b4c2a6db4a92c68d5b8e0b407ac23c67eeab922d6f` (838 classes). Activation
   is only through `python -m pipeline.model_registry approve`; the previous Myanmar
   model stays archived and `rollback --kind handwriting` restores it.
5. **Production image includes onnxruntime.** Root `Dockerfile` and `backend/Dockerfile`
   install `ai-engine/requirements-onnx.txt` (`onnxruntime>=1.19`) so the backend
   container can load an active `.onnx` handwriting artifact. The model files are baked
   into the image through `COPY ai-engine /app/ai-engine`; uploaded scans remain in
   S3-compatible storage, not the ephemeral container disk.
6. **Safety contract unchanged.** Handwriting output remains a suggestion only:
   confidence threshold >= 0.50, `handwriting_suggested:<field>` evidence,
   `human_verification_required` warnings and step-8 human approval are unchanged.
   No cloud AI or runtime training is introduced.
7. **Smoke and packaging tests.** `scripts/smoke-handwriting.py` runs one synthetic-line
   inference against the active or explicitly supplied model; automated tests cover
   both Dockerfiles' onnxruntime installation, the PaddleOCR sidecar profile and the
   smoke script.

## Consequences

- English handwriting suggestions can run locally on CPU in the backend container.
  Myanmar handwriting suggestions are unavailable while the English model is active;
  rollback restores the previous model.
- The model was fine-tuned on public IAM words; bank-form and D20 accuracy remain
  unmeasured and must be reviewed before claiming production accuracy. Bank-approved
  English samples are needed for domain fine-tuning.
- Image size grows by the `onnxruntime` wheel and the ~7.6 MB model; cold-start smoke
  tests and per-form CPU latency should be checked on the target instance.
