r"""Offline digit-model retraining from an approved D50 training-pool export (D51).

Reads only the administrator-exported ZIP (`manifest.jsonl` + approved crops), groups
samples by form ID, freezes a deterministic form-grouped holdout and writes a new
candidate `.npz` artifact. It never reads the D17/D20 evaluation corpus and never runs in
the deployed runtime. Register/approve the candidate explicitly with
`python -m pipeline.model_registry`.

Usage (from `ai-engine/`):

    ..\.venv\Scripts\python.exe tools\retrain_digit_model.py --export approved.zip
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
import zipfile
from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from pipeline.digits import _mnist_canvas
from pipeline.segmentation import extract_ink_mask


@dataclass(frozen=True)
class DigitSample:
    sample_id: str
    form_id: str
    field: str
    label: int
    canvas: np.ndarray


def load_digit_samples(export_zip: str | Path) -> list[DigitSample]:
    samples: list[DigitSample] = []
    with zipfile.ZipFile(export_zip) as archive:
        names = set(archive.namelist())
        if "manifest.jsonl" not in names:
            raise ValueError("training export has no manifest.jsonl")
        for line in archive.read("manifest.jsonl").decode("utf-8").splitlines():
            if not line.strip():
                continue
            item = json.loads(line)
            if item.get("kind") != "digit":
                continue
            label = str(item.get("label", "")).strip()
            crop_name = str(item.get("crop", ""))
            if not (len(label) == 1 and label.isdigit()) or crop_name not in names:
                continue
            raw = np.frombuffer(archive.read(crop_name), dtype=np.uint8)
            gray = cv2.imdecode(raw, cv2.IMREAD_GRAYSCALE)
            if gray is None or gray.size == 0:
                continue
            canvas = _mnist_canvas(extract_ink_mask(gray))
            if canvas is None:
                continue
            samples.append(
                DigitSample(
                    sample_id=str(item.get("sample_id", "")),
                    form_id=str(item.get("form_id", "")),
                    field=str(item.get("field", "")),
                    label=int(label),
                    canvas=canvas,
                )
            )
    return samples


def split_by_form(
    samples: list[DigitSample], *, holdout_mod: int = 5
) -> tuple[list[DigitSample], list[DigitSample]]:
    """Deterministic frozen form-grouped split; no form appears on both sides."""
    forms = sorted({sample.form_id for sample in samples})
    if len(forms) < 2:
        return list(samples), []
    holdout_forms = {
        form
        for form in forms
        if int(hashlib.sha256(form.encode("utf-8")).hexdigest(), 16) % holdout_mod == 0
    }
    if not holdout_forms:
        holdout_forms = {forms[-1]}
    train = [sample for sample in samples if sample.form_id not in holdout_forms]
    holdout = [sample for sample in samples if sample.form_id in holdout_forms]
    return train, holdout


def _softmax(logits: np.ndarray) -> np.ndarray:
    shifted = logits - logits.max(axis=1, keepdims=True)
    exp = np.exp(shifted)
    return exp / exp.sum(axis=1, keepdims=True)


def train_digit_classifier(
    x: np.ndarray,
    y: np.ndarray,
    *,
    hidden: int = 96,
    epochs: int = 20,
    seed: int = 20261218,
    learning_rate: float = 4e-3,
    batch: int = 64,
) -> dict[str, np.ndarray]:
    rng = np.random.default_rng(seed)
    w1 = rng.normal(0.0, np.sqrt(2.0 / 784.0), (784, hidden)).astype(np.float32)
    b1 = np.zeros(hidden, dtype=np.float32)
    w2 = rng.normal(0.0, np.sqrt(2.0 / hidden), (hidden, 10)).astype(np.float32)
    b2 = np.zeros(10, dtype=np.float32)
    params = [w1, b1, w2, b2]
    m = [np.zeros_like(param) for param in params]
    v = [np.zeros_like(param) for param in params]
    beta1, beta2, eps = 0.9, 0.999, 1e-8
    step = 0
    order = np.arange(x.shape[0])
    for _ in range(epochs):
        rng.shuffle(order)
        for start in range(0, x.shape[0], batch):
            indices = order[start : start + batch]
            features = x[indices]
            targets = y[indices]
            hidden_act = np.maximum(0.0, features @ w1 + b1)
            logits = hidden_act @ w2 + b2
            probs = _softmax(logits)
            one_hot = np.zeros_like(probs)
            one_hot[np.arange(targets.shape[0]), targets] = 1.0
            diff = (probs - one_hot) / targets.shape[0]
            grad_w2 = hidden_act.T @ diff
            grad_b2 = diff.sum(axis=0)
            grad_hidden = diff @ w2.T
            grad_hidden[hidden_act <= 0.0] = 0.0
            grad_w1 = features.T @ grad_hidden
            grad_b1 = grad_hidden.sum(axis=0)
            step += 1
            for index, (param, grad) in enumerate(
                zip(params, (grad_w1, grad_b1, grad_w2, grad_b2))
            ):
                m[index] = beta1 * m[index] + (1.0 - beta1) * grad
                v[index] = beta2 * v[index] + (1.0 - beta2) * (grad * grad)
                m_hat = m[index] / (1.0 - beta1**step)
                v_hat = v[index] / (1.0 - beta2**step)
                param -= learning_rate * m_hat / (np.sqrt(v_hat) + eps)
    return {"W1": w1, "b1": b1, "W2": w2, "b2": b2}


def accuracy(weights: dict[str, np.ndarray], x: np.ndarray, y: np.ndarray) -> float:
    if x.shape[0] == 0:
        return 0.0
    hidden = np.maximum(0.0, x @ weights["W1"] + weights["b1"])
    probs = _softmax(hidden @ weights["W2"] + weights["b2"])
    return float((probs.argmax(axis=1) == y).mean())


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--export", type=Path, required=True, help="approved export ZIP")
    parser.add_argument(
        "--output",
        type=Path,
        default=ROOT / "models" / "digit_mlp_candidate.npz",
    )
    parser.add_argument("--epochs", type=int, default=20)
    parser.add_argument("--hidden", type=int, default=96)
    parser.add_argument("--seed", type=int, default=20261218)
    args = parser.parse_args(argv)
    samples = load_digit_samples(args.export)
    if not samples:
        print("error: export contained no usable approved digit samples", file=sys.stderr)
        return 2
    train, holdout = split_by_form(samples)
    if not train:
        train, holdout = holdout, []
    x_train = np.stack([sample.canvas for sample in train]).reshape(-1, 784)
    y_train = np.asarray([sample.label for sample in train], dtype=np.int64)
    weights = train_digit_classifier(
        x_train,
        y_train,
        hidden=args.hidden,
        epochs=args.epochs,
        seed=args.seed,
    )
    train_accuracy = accuracy(weights, x_train, y_train)
    holdout_accuracy = (
        accuracy(
            weights,
            np.stack([sample.canvas for sample in holdout]).reshape(-1, 784),
            np.asarray([sample.label for sample in holdout], dtype=np.int64),
        )
        if holdout
        else None
    )
    args.output.parent.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(
        args.output,
        W1=weights["W1"],
        b1=weights["b1"],
        W2=weights["W2"],
        b2=weights["b2"],
        version=np.array("digit-mlp-v2"),
        hidden=np.array(args.hidden, dtype=np.int32),
        train_samples=np.array(len(train), dtype=np.int32),
        holdout_samples=np.array(len(holdout), dtype=np.int32),
        holdout_accuracy=np.array(
            holdout_accuracy if holdout_accuracy is not None else -1.0,
            dtype=np.float32,
        ),
    )
    print(
        f"saved {args.output} ({args.output.stat().st_size} bytes); "
        f"train={len(train)} acc={train_accuracy:.4f}; "
        f"holdout={len(holdout)} acc="
        + (f"{holdout_accuracy:.4f}" if holdout_accuracy is not None else "n/a")
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
