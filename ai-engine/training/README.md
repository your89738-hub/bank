# Handwriting recognition training (offline, Colab T4)

This folder trains a new handwriting line recognizer without changing the runtime
engine. Nothing here is imported by the deployed backend or `pipeline/`.

- **Detection**: the template already defines every field box (`models/template_mcb_v2.json`),
  so YOLO is optional and only useful if you later annotate real photos where alignment
  fails. It is not needed for the first training round.
- **Recognition**: a compact CNN + BiLSTM + CTC line model (`train_ctc_recognizer.py`)
  trained from labelled line crops. It runs on a Colab T4 in minutes per epoch and can be
  exported to ONNX for CPU inference later.
- **Evaluation**: CER / exact match (`metrics.py`) and the existing
  `pipeline/evaluate.py` harness for form-level fields.

## Privacy and data rules (must follow)

1. **Never train on the D17/D20/D26 evaluation corpus.** It is evaluation-only.
2. Use only (a) administrator-approved **D50 export** samples or (b) form images whose
   customer consent/anonymisation is documented. The D50 export contains only approved,
   non-expired samples.
3. Colab is a third-party machine. Uploading real customer PII there needs the bank's
   authorisation and contracts, like the D52/D53 cloud providers. If that is not in
   place, use synthetic or anonymised data only.
4. Dataset folders, label files, checkpoints and the character dictionary contain
   customer text. Keep them **outside the repository**, protect them (encrypted Drive
   folder or temporary disk) and delete them after training.
5. `prepare_recognition_dataset.py` refuses to write inside the repository by default;
   `--allow-inside-repo` exists only for synthetic fixtures.
6. A trained checkpoint derived from customer data is sensitive until the D50/D51
   registry review approves it. Do not commit it.

## Files

| File | Purpose |
|------|---------|
| `prepare_recognition_dataset.py` | Build inference-consistent line crops, label files and `my_dict.txt` from an approved D50 ZIP or a form/label JSONL manifest |
| `import_roboflow_yolo.py` | Convert a Roboflow YOLO export + text manifest into a recognition dataset (form-grouped split) |
| `import_lines.py` | Import a generic line dataset (CSV/JSONL `image,text,group`, e.g. IAM) with a group-safe split |
| `convert_iam.py` | Convert IAM `lines.txt` + line images to the `image,text,group` CSV |
| `convert_iam_words.py` | Convert an IAM `words.txt` + word-image mirror to the same CSV |
| `ANNOTATION.md`, `roboflow_classes.txt`, `roboflow_classes.json` | Roboflow class list (77 classes across pages 01 and 04) and annotation rules for the M CB form |
| `train_ctc_recognizer.py` | Train the CNN+BiLSTM+CTC model on GPU (dropout, augmentation, warm-up + cosine LR, early stopping, resume, beam validation, CER, checkpoint / optional ONNX) |
| `export_onnx.py` | Re-export an existing `.pt` checkpoint to ONNX + vocabulary without retraining |
| `finetune_paddleocr.py` | Scaffold PaddleOCR 2.x English fine-tuning: character dict, PaddleOCR label lists, runnable train/export scripts, 48px ONNX sidecar and runtime verification |
| `requirements-paddleocr.txt` | Extra package notes for the PaddleOCR scaffold (PaddlePaddle/PaddleOCR are installed separately in Colab) |
| `ctc_decode.py` | Greedy and prefix beam-search CTC decoding helpers (validation-time beam) |
| `schedule.py` | Warm-up + cosine learning-rate helper for the trainer |
| `bootstrap_english_model.py` | Synthetic Latin-font bootstrap for an English handwriting artifact (plumbing only) |
| `metrics.py` | CER, WER and exact-match helpers |
| `colab_handwriting_training.ipynb` | Starter Colab notebook (T4) |
| `requirements-colab.txt` | Extra Colab packages (torch ships with Colab) |

## Roboflow annotation -> Colab training

Roboflow is used only as an offline annotation/dataset tool; the deployed runtime stays
local (D54). A **YOLO export carries boxes and class IDs, not arbitrary Myanmar text**,
so recognition needs the text from somewhere:

1. In Roboflow, draw one box per handwriting field and name the class exactly as the
   canonical field (`full_name`, `address`, `father_name`, ...).
2. Export the version in **YOLOv8/YOLO** format (`data.yaml`, `train/images`,
   `train/labels`, `valid/...`, `test/...`).
3. Supply the exact text for each box as a JSONL manifest
   (`{"image": "train/images/001.png", "labels": {"full_name": "???"}}`) - the same shape
   as `pipeline/evaluate.py`. `--class-as-label` is only for a small fixed vocabulary
   where the class name itself is the text.
4. Convert it to a recognition dataset:

   ```bash
   python training/import_roboflow_yolo.py \
       --export /content/roboflow-export \
       --transcriptions /content/manifest.jsonl \
       --output /content/handwriting \
       --regroup --form-pattern "^(FORM\d+)"
   ```

   `--regroup` ignores Roboflow's random split and groups by form, so one form never
   appears in both training and validation. Class names that are not D51 handwriting
   fields are counted and skipped; boxes without a transcription are skipped too.

5. Train with `train_ctc_recognizer.py` as below. Keep the export, manifest, crops and
   checkpoint outside the repository; they contain customer text.

**Privacy:** uploading real forms to Roboflow needs the bank's authorisation and
data-processing terms, and the D17/D20 evaluation corpus must never be uploaded or used
for training.

## Line datasets (IAM and similar)

For a line-level handwriting dataset (for example IAM English lines), convert it to a
CSV with a header `image,text,group` - `group` must be the writer or source ID so the
split never puts one writer on both sides - then import. IAM's own `ascii/lines.txt`
format is handled by the converter:

```bash
python training/convert_iam.py --iam-root /content/iam --output-csv /content/iam_lines.csv
python training/import_lines.py --csv /content/iam_lines.csv --output /content/handwriting
```

If the mirror ships only word images plus `words.txt` (no line metadata):

```bash
python training/convert_iam_words.py --iam-root /kaggle/input/iam-handwriting-word-database \
    --output-csv /content/iam_words.csv
python training/import_lines.py --csv /content/iam_words.csv --output /content/handwriting
python training/train_ctc_recognizer.py --train-labels /content/handwriting/rec_gt_train.txt \
    --val-labels /content/handwriting/rec_gt_val.txt --dict /content/handwriting/my_dict.txt \
    --output /content/handwriting/line_ctc.pt --export-onnx /content/handwriting/line_ctc.onnx \
    --epochs 40 --batch-size 16
```

The improved defaults (hidden 192, dropout 0.2, stronger augmentation, warm-up/cosine LR,
early stopping and beam validation) are used automatically. `--patience 0` disables early
stopping, `--beam-samples 0` runs beam validation on the whole validation split, and
`--resume /content/handwriting/line_ctc.pt --epochs 60` continues an interrupted run from
its best checkpoint. Check the dataset licence before use (IAM is free for research; commercial deployment
needs its own review). Public line data is for pretraining only - bank accuracy is
measured on the D20 corpus after fine-tuning on bank samples.

## English handwriting

English/Latin handwriting uses the **same** pipeline: `my_dict.txt` is generated from
the labels, so a Latin dictionary needs no code change. Two cautions:

- The shipped `handwriting_line_v1.npz` is Myanmar-only. Train an English (or mixed)
  artifact and approve it through `pipeline.model_registry`; never overwrite the active
  model without review.
- The backend accepts English suggestions for the same 15 D51 fields with the same
  `handwriting_suggested` / `human_verification_required` warnings.

```bash
# Synthetic Latin-font bootstrap (plumbing only; strips spaces for the MLP)
python training/bootstrap_english_model.py --output /content/english_handwriting_line_v1.npz

# Real English training: Roboflow YOLO (class = field) + exact English transcriptions
python training/import_roboflow_yolo.py --export /content/roboflow-export \
    --transcriptions /content/english_manifest.jsonl --output /content/handwriting \
    --regroup --form-pattern "^(FORM\\d+)"
python training/train_ctc_recognizer.py --train-labels /content/handwriting/rec_gt_train.txt \
    --val-labels /content/handwriting/rec_gt_val.txt --dict /content/handwriting/my_dict.txt \
    --output /content/handwriting/english_ctc.pt --epochs 40 --batch-size 16
```

The BiLSTM CTC model is the CPU-friendly default and can learn word spaces; TrOCR is
another option for Latin (its pretrained vocabulary is Latin) but is much slower on CPU.
Do not mix scripts in one model unless the dictionary covers both, and evaluate each
script separately. Start with ~1,000 transcribed lines, preferably 5,000+, with a
form-grouped holdout.

### Publishing an ONNX model to the runtime

`train_ctc_recognizer.py --export-onnx model.onnx` also writes
`model.onnx.vocab.json` (vocabulary, height, max width). If the export fails for a
missing `onnxscript` package (newer PyTorch needs it), install `onnx onnxscript` and
re-export the saved checkpoint without retraining:

```bash
pip install -q onnx onnxscript onnxruntime
python training/export_onnx.py --checkpoint /content/handwriting/line_ctc.pt \
    --output /content/handwriting/line_ctc.onnx
``` The runtime selects the ONNX
CTC recognizer when the active handwriting registry entry points at an `.onnx` file
with that `vocabulary_file`:

```bash
python -m pipeline.model_registry register --kind handwriting \
  --file model.onnx --name english_handwriting_line_v1 --version english-line-v1 \
  --vocabulary model.onnx.vocab.json
python -m pipeline.model_registry approve english_handwriting_line_v1
python -m pipeline.model_registry verify
```

Install `requirements-onnx.txt` (`onnxruntime`) in the deployment that activates an
ONNX model; both production Dockerfiles install it (`Dockerfile`, `backend/Dockerfile`,
D57). The previous model stays registered as `archived` and can be restored with
`rollback --kind handwriting`. The English-only production path uses the PaddleOCR
profile and duplicate official-dictionary entries; see D57 for the verified ONNX
workaround and current evaluation limits. Run `scripts/smoke-handwriting.py` in the
container to check that the active model loads and completes one synthetic-line
inference.

## Data formats

**Path A - administrator-approved D50 export (recommended).** The ZIP from
`GET /api/training/export` with `manifest.jsonl` (`sample_id`, `form_id`, `field`,
`kind`, `label`, `crop`) and `crops/<sample_id>.png`. Only `kind: handwriting` rows are
used; splitting groups by `form_id`.

**Path B - labelled form images.** A JSONL manifest (same shape as
`pipeline/evaluate.py`):

```json
{"image": "forms/001.png", "labels": {"full_name": "ဦးဘ", "address": "ရန်ကုန်"}}
```

Only the 15 D51 handwriting fields are cropped; other labels are ignored. Each label
must be the exact text a human checked against the form.

## Colab T4 steps

1. Open <https://colab.research.google.com>, **Runtime -> Change runtime type ->
   T4 GPU**, then **Connect**.
2. Get the code and data onto the machine. Either clone the repository (private repos
   need a token from **Colab Secrets**, never hard-coded in a cell) or upload the
   `ai-engine` folder. Put the sensitive dataset on the Colab temporary disk or an
   encrypted Drive folder, not in the repository.
3. Install the extra packages:

   ```bash
   %cd /content/bank/ai-engine
   !python -m pip install -q -r training/requirements-colab.txt
   ```

4. Build the dataset from an approved export:

   ```bash
   !python training/prepare_recognition_dataset.py \
       --pool-export /content/approved.zip \
       --output /content/handwriting
   ```

   or from a labelled form manifest:

   ```bash
   !python training/prepare_recognition_dataset.py \
       --manifest /content/manifest.jsonl \
       --output /content/handwriting
   ```

   Read `dataset_stats.json` (counts only). If `lines_total` is small (under a few
   hundred), collect more approved samples before training; Myanmar script has ~60+
   classes and tail classes will overfit.

5. Train on the T4:

   ```bash
   !python training/train_ctc_recognizer.py \
       --train-labels /content/handwriting/rec_gt_train.txt \
       --val-labels /content/handwriting/rec_gt_val.txt \
       --dict /content/handwriting/my_dict.txt \
       --output /content/handwriting/handwriting_ctc.pt \
       --export-onnx /content/handwriting/handwriting_ctc.onnx \
       --epochs 40 --batch-size 16 --workers 2
   ```

   The script keeps the checkpoint with the best validation CER and writes
   `training_history.json` plus `validation_report.json`. Defaults: hidden 192, dropout
   0.2, 2 warm-up epochs + cosine decay, early stopping after 10 epochs without a new
   best (`--patience 0` disables), and final beam search (`--beam-width 5`) on the first
   500 validation samples (`--beam-samples 0` uses all). The report also includes greedy
   decoding on the exact same 500 samples so beam and greedy comparisons are fair. Expect roughly 20-60 minutes for
   a few thousand lines on a T4 - an estimate, not a measured claim.

   To continue a run (for example after Colab disconnected), point `--resume` at the
   saved checkpoint and raise `--epochs` to the new total; the checkpoint keeps the best
   weights, optimizer state and architecture, and the run starts from its best epoch:

   ```bash
   !python training/train_ctc_recognizer.py \
       --train-labels /content/handwriting/rec_gt_train.txt \
       --val-labels /content/handwriting/rec_gt_val.txt \
       --dict /content/handwriting/my_dict.txt \
       --output /content/handwriting/handwriting_ctc.pt \
       --resume /content/handwriting/handwriting_ctc.pt \
       --epochs 80
   ```

   Older checkpoints (hidden 128, trained before dropout) resume with their saved
   architecture; train a new hidden-192 model from scratch to pick up the larger model.

6. Inspect the validation CER. Only a held-out, form-grouped CER is meaningful; do not
   report training accuracy. Compare it with the current bootstrap model using the same
   lines before claiming an improvement.

7. Copy the checkpoint to your own encrypted Drive and **delete the Colab disk data**:

   ```python
   from google.colab import drive
   drive.mount('/content/drive')
   !cp /content/handwriting/handwriting_ctc.pt /content/drive/MyDrive/openflow-models/
   ```

8. Integration is a separate step: convert the checkpoint into the shipped artifact,
   register it with `pipeline.model_registry` (D50/D51), measure CPU latency, run the
   D20 evaluation, and record a new decision. The runtime still uses the current
   engine until then.

## PaddleOCR English fine-tune (pretrained, recommended next step)

The from-scratch CRNN improves quickly at first (IAM word validation CER ~0.38, exact
~34%) but then overfits training writers when resumed: training loss keeps falling while
held-out writer CER rises. The scaffold below prepares a **PaddleOCR 2.x English
recognition** fine-tune instead. It never imports PaddlePaddle into `pipeline/` or the
backend; only the exported ONNX model and its vocabulary sidecar are used at runtime.

1. In Colab, clone a PaddleOCR **2.x** checkout to `/content/PaddleOCR` (the generated
   scripts call `tools/train.py`, `tools/export_model.py` and the default base config
   `configs/rec/PP-OCRv3/en_PP-OCRv3_rec.yml`; PaddleOCR 3.x layouts may differ, edit
   the generated scripts if needed). Install a matching PaddlePaddle GPU wheel from the
   official install selector, the PaddleOCR checkout's `requirements.txt`, and
   `training/requirements-paddleocr.txt` (`paddle2onnx`). Also install
   `training/requirements-colab.txt` for `onnx`/`onnxruntime`.
2. Obtain the official English recognition pretrained weights (for example
   `en_PP-OCRv3_rec` from the PaddleOCR model zoo) and unpack them locally. This is a
   public model download, not customer data. Keep datasets/crops on the Colab temporary
   disk or an encrypted Drive folder and never use the D17/D20 corpus for training.
3. Prepare the scaffold from the imported line dataset (`import_lines.py` output):

   ```bash
   python training/finetune_paddleocr.py prepare \
       --paddleocr-root /content/PaddleOCR \
       --train-labels /content/handwriting/rec_gt_train.txt \
       --val-labels /content/handwriting/rec_gt_val.txt \
       --output-dir /content/paddleocr \
       --pretrained-model /content/pretrained/en_PP-OCRv3_rec/best_accuracy \
       --epochs 20 --batch-size 16 --workers 2
   ```

   It writes into `/content/paddleocr`:
   - `ppocr_dict.txt` - unique characters from the training labels (no space; PaddleOCR
     adds the space token because `use_space_char=True`);
   - `train_list.txt` / `val_list.txt` - PaddleOCR `image<TAB>label` format with absolute
     image paths (the original relative dataset folders are not moved or copied);
   - `finetune.sh` - runs PaddleOCR `tools/train.py` with `-o` overrides for the dict,
     label lists, epochs, batch size and eval interval. Pass `--resume
     /content/paddleocr/checkpoints/best_accuracy` instead of `--pretrained-model` to
     continue a run, or `--scratch` only for debugging. `--max-text-length` defaults to
     64 because bank addresses/names are longer than the base config's 25.
   - `export_onnx.sh` - runs PaddleOCR `tools/export_model.py` on `best_accuracy` and
     `paddle2onnx` with dynamic width (`{'x': [1, 3, 48, -1]}` by default);
   - `paddleocr_en.onnx.vocab.json` - runtime sidecar with the vocabulary and the
     `preprocess: "paddleocr"` profile (48px, 3-channel BGR normalised to `[-1, 1]`,
     `output: "auto"` detects logits vs probabilities). `--onnx-output` and
     `--max-width` control the target/model width cap (default 640).
4. Train and export from the Colab cell:

   ```bash
   bash /content/paddleocr/finetune.sh
   bash /content/paddleocr/export_onnx.sh
   ```

   Keep the best checkpoint and logs outside the repository. PaddleOCR prints its own
   validation CER/accuracy during training; a single noisy eval is not enough to claim
   an improvement.
5. Verify the ONNX artifact locally with the runtime recognizer (same preprocessing as
   production, greedy CTC decode):

   ```bash
   python training/finetune_paddleocr.py verify \
       --onnx /content/paddleocr/paddleocr_en.onnx \
       --vocabulary /content/paddleocr/paddleocr_en.onnx.vocab.json \
       --val-labels /content/handwriting/rec_gt_val.txt --limit 200 \
       --report /content/paddleocr/onnx_report.json
   ```

   Compare `cer`/`exact` with the PaddleOCR eval (same validation lines). If the ONNX
   output is already softmax probabilities the `auto` mode keeps them; if the export
   changes head output, pass `--output-mode logits` or `probabilities` to `prepare`.
6. Register the `.onnx` + `.vocab.json` with `pipeline.model_registry` only after human
   review and the D20 evaluation, exactly like the CTC artifact (`verify` command in
   "Publishing an ONNX model to the runtime"). The active Myanmar model stays unchanged
   and rollback remains available.

**Privacy:** generated scripts and plans contain only file paths and the character set,
never label text. Do not commit checkpoints, ONNX files, datasets, reports with customer
text or generated scripts containing customer paths.

## Model alternatives

| Approach | Fit for this project |
|----------|----------------------|
| **CRNN + CTC (this scaffold)** | Small, fast on CPU after ONNX export, trainable on T4; best first experiment |
| **PaddleOCR recognition fine-tune** | Pretrained English/Myanmar recognition models; `finetune_paddleocr.py` prepares fine-tune + ONNX export; CPU-friendly mobile models |
| **TrOCR fine-tune** | Strong handwriting architecture, but its pretrained vocabulary is Latin; Myanmar needs a new tokenizer and the transformer is slow on CPU |
| **VLM (Qwen-VL etc.)** | Can read whole fields with context, but heavy, Burmese support unverified and CPU inference impractical |

## What is verified

- Dataset preparation, metrics and the privacy guard are unit-tested on synthetic
  images.
- The checkpoint/ONNX training path cannot be executed in this repository's CPU-only
  environment; it is written for Colab and must be validated there.
- **Real handwriting accuracy is not claimed.** It is measured only after training and
  evaluation on labelled production samples and the D20 corpus (D28).
