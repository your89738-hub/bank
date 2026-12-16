"""Train the small local digit classifier from MNIST + synthetic font glyphs (offline tool).

D18 forbids training a Burmese handwriting model and the deployed system never trains.
This script is run by hand before release to produce the versioned artifact
`models/digit_mlp_v1.npz`, which the engine only reads. MNIST is a public benchmark
dataset and the synthetic glyph pool is rendered from system fonts (not customer data,
not the bank's evaluation corpus). No real bank form images are used for training.

Usage (from `ai-engine/`):

    ..\\.venv\\Scripts\\python.exe tools\\train_digit_model.py --data-dir <mnist gz dir>
"""

from __future__ import annotations

import argparse
import gzip
import hashlib
import os
import struct
import sys
import time
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from pipeline.digits import _mnist_canvas
from pipeline.segmentation import extract_ink_mask

TRAIN_FILES = ("train-images-idx3-ubyte.gz", "train-labels-idx1-ubyte.gz")
TEST_FILES = ("t10k-images-idx3-ubyte.gz", "t10k-labels-idx1-ubyte.gz")
MNIST_SHA256 = {
    "train-images-idx3-ubyte.gz": (
        "440fcabf73cc546fa21475e81ea370265605f56be210a4024d2ca8f203523609"
    ),
    "train-labels-idx1-ubyte.gz": (
        "3552534a0a558bbed6aed32b30c495cca23d567ec52cac8be1a0730e8010255c"
    ),
    "t10k-images-idx3-ubyte.gz": (
        "8d422c7b0a1c1c79245a5bcf07fe86e33eeafee792b84584aec276f5a2dbc4e6"
    ),
    "t10k-labels-idx1-ubyte.gz": (
        "f7ae60f92e00ec6debd23a6088c31dbd2371eca3ffa0defaefb259924204aec6"
    ),
}
FONT_CHOICES = (
    "segoepr.ttf",
    "Inkfree.ttf",
    "comic.ttf",
    "segoesc.ttf",
    "Gabriola.ttf",
    "arial.ttf",
    "arialbd.ttf",
    "calibri.ttf",
    "segoeuib.ttf",
    "times.ttf",
)
FONT_DIRS = (
    Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts",
    Path("/usr/share/fonts/truetype/dejavu"),
    Path("/usr/share/fonts/truetype/liberation"),
)
FALLBACK_FONTS = (
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
)


def load_images(path: Path) -> np.ndarray:
    with gzip.open(path, "rb") as handle:
        magic, count, rows, cols = struct.unpack(">IIII", handle.read(16))
        if magic != 2051:
            raise ValueError(f"bad MNIST image magic in {path.name}: {magic}")
        data = np.frombuffer(handle.read(), dtype=np.uint8)
    return data.reshape(count, rows, cols)


def load_labels(path: Path) -> np.ndarray:
    with gzip.open(path, "rb") as handle:
        magic, count = struct.unpack(">II", handle.read(8))
        if magic != 2049:
            raise ValueError(f"bad MNIST label magic in {path.name}: {magic}")
        data = np.frombuffer(handle.read(), dtype=np.uint8)
    if data.shape[0] != count:
        raise ValueError(f"truncated labels in {path.name}")
    return data


def _available_fonts() -> list[Path]:
    paths: list[Path] = []
    for name in FONT_CHOICES:
        for folder in FONT_DIRS:
            candidate = folder / name
            if candidate.is_file():
                paths.append(candidate)
                break
    for fallback in FALLBACK_FONTS:
        candidate = Path(fallback)
        if candidate.is_file() and candidate not in paths:
            paths.append(candidate)
    return paths


def build_font_pool(
    rng: np.random.Generator, *, per_font_digit: int = 40
) -> tuple[np.ndarray, np.ndarray]:
    """Render synthetic digits through the same ink/canvas path the engine uses."""
    fonts = _available_fonts()
    if not fonts:
        print("warning: no system fonts found; training on MNIST only", flush=True)
        return np.zeros((0, 28, 28), dtype=np.uint8), np.zeros((0,), dtype=np.uint8)
    images: list[np.ndarray] = []
    labels: list[int] = []
    cell_w, cell_h = 50, 68
    for font_path in fonts:
        for digit in range(10):
            for _ in range(per_font_digit):
                size = int(rng.integers(40, 61))
                try:
                    font = ImageFont.truetype(str(font_path), size=size)
                except OSError:
                    continue
                glyph = Image.new("L", (cell_w, cell_h), 252)
                draw = ImageDraw.Draw(glyph)
                ox = int(rng.integers(-2, 3))
                oy = int(rng.integers(-2, 3))
                draw.text(
                    (cell_w / 2 + ox, cell_h / 2 + oy),
                    str(digit),
                    fill=int(rng.integers(10, 65)),
                    font=font,
                    anchor="mm",
                )
                angle = float(rng.uniform(-9.0, 9.0))
                if abs(angle) > 0.1:
                    glyph = glyph.rotate(
                        angle,
                        resample=Image.BICUBIC,
                        fillcolor=252,
                        center=(cell_w / 2, cell_h / 2),
                    )
                array = np.asarray(glyph, dtype=np.uint8)
                ink = extract_ink_mask(array)
                canvas = _mnist_canvas(ink)
                if canvas is None:
                    continue
                images.append(np.clip(canvas * 255.0, 0, 255).astype(np.uint8))
                labels.append(digit)
    print(
        f"font pool: {len(images)} glyphs from {len(fonts)} fonts",
        flush=True,
    )
    return np.stack(images), np.asarray(labels, dtype=np.uint8)


def augment(image: np.ndarray, rng: np.random.Generator) -> np.ndarray:
    """Random affine jitter plus optional stroke-weight change (broadens the pool)."""
    angle = rng.uniform(-9.0, 9.0)
    scale = rng.uniform(0.88, 1.08)
    shear = rng.uniform(-0.10, 0.10)
    tx, ty = rng.uniform(-1.2, 1.2, size=2)
    matrix = cv2.getRotationMatrix2D((14.0, 14.0), angle, scale)
    matrix[0, 1] += shear
    matrix[0, 2] += tx
    matrix[1, 2] += ty
    warped = cv2.warpAffine(
        image,
        matrix,
        (28, 28),
        flags=cv2.INTER_LINEAR,
        borderMode=cv2.BORDER_CONSTANT,
        borderValue=0,
    )
    roll = rng.random()
    if roll < 0.18:
        warped = cv2.dilate(warped, np.ones((2, 2), np.uint8))
    elif roll > 0.86:
        warped = cv2.erode(warped, np.ones((2, 2), np.uint8))
    return warped


def softmax(logits: np.ndarray) -> np.ndarray:
    shifted = logits - logits.max(axis=1, keepdims=True)
    exp = np.exp(shifted)
    return exp / exp.sum(axis=1, keepdims=True)


def evaluate(
    x: np.ndarray,
    y: np.ndarray,
    w1: np.ndarray,
    b1: np.ndarray,
    w2: np.ndarray,
    b2: np.ndarray,
    batch: int = 2048,
) -> float:
    correct = 0
    for start in range(0, x.shape[0], batch):
        chunk = x[start : start + batch]
        hidden = np.maximum(0.0, chunk @ w1 + b1)
        logits = hidden @ w2 + b2
        probs = softmax(logits)
        correct += int((probs.argmax(axis=1) == y[start : start + batch]).sum())
    return correct / x.shape[0]


def train(
    train_images: np.ndarray,
    train_labels: np.ndarray,
    test_images: np.ndarray,
    test_labels: np.ndarray,
    font_images: np.ndarray,
    font_labels: np.ndarray,
    *,
    epochs: int,
    hidden: int,
    seed: int,
) -> tuple[dict[str, np.ndarray], float, float]:
    rng = np.random.default_rng(seed)
    x_test = test_images.reshape(-1, 784).astype(np.float32) / 255.0
    x_font = font_images.reshape(-1, 784).astype(np.float32) / 255.0
    w1 = rng.normal(0.0, np.sqrt(2.0 / 784.0), size=(784, hidden)).astype(np.float32)
    b1 = np.zeros(hidden, dtype=np.float32)
    w2 = rng.normal(0.0, np.sqrt(2.0 / hidden), size=(hidden, 10)).astype(np.float32)
    b2 = np.zeros(10, dtype=np.float32)
    params = [w1, b1, w2, b2]
    m = [np.zeros_like(p) for p in params]
    v = [np.zeros_like(p) for p in params]

    mnist_batch = 96
    font_batch = 32 if font_images.shape[0] > 0 else 0
    mnist_batch + font_batch
    beta1, beta2, eps = 0.9, 0.999, 1e-8
    step = 0
    best_score = -1.0
    best_accuracy = 0.0
    best_font_accuracy = 0.0
    best = {name: value.copy() for name, value in zip(("W1", "b1", "W2", "b2"), params)}
    order = np.arange(train_images.shape[0])

    for epoch in range(1, epochs + 1):
        started = time.perf_counter()
        rng.shuffle(order)
        learning_rate = 1.2e-3 * (0.5 ** ((epoch - 1) / 4.0))
        total_loss = 0.0
        batches = 0

        for start in range(0, order.shape[0], mnist_batch):
            indices = order[start : start + mnist_batch]
            raw_parts = [train_images[indices]]
            label_parts = [train_labels[indices]]
            if font_batch:
                font_indices = rng.integers(0, font_images.shape[0], size=font_batch)
                raw_parts.append(font_images[font_indices])
                label_parts.append(font_labels[font_indices])
            raw = np.concatenate(raw_parts, axis=0)
            y = np.concatenate(label_parts, axis=0)
            augmented = np.empty_like(raw)
            for index, image in enumerate(raw):
                augmented[index] = augment(image, rng)
            x = augmented.reshape(-1, 784).astype(np.float32) / 255.0

            hidden_act = np.maximum(0.0, x @ w1 + b1)
            logits = hidden_act @ w2 + b2
            probs = softmax(logits)
            one_hot = np.zeros_like(probs)
            one_hot[np.arange(y.shape[0]), y] = 1.0
            total_loss += (
                float(-np.sum(np.log(probs[np.arange(y.shape[0]), y] + 1e-9))) / y.shape[0]
            )
            batches += 1

            diff = (probs - one_hot) / y.shape[0]
            grad_w2 = hidden_act.T @ diff
            grad_b2 = diff.sum(axis=0)
            grad_hidden = diff @ w2.T
            grad_hidden[hidden_act <= 0.0] = 0.0
            grad_w1 = x.T @ grad_hidden
            grad_b1 = grad_hidden.sum(axis=0)
            grads = [grad_w1, grad_b1, grad_w2, grad_b2]

            step += 1
            for index, (param, grad) in enumerate(zip(params, grads)):
                m[index] = beta1 * m[index] + (1.0 - beta1) * grad
                v[index] = beta2 * v[index] + (1.0 - beta2) * (grad * grad)
                m_hat = m[index] / (1.0 - beta1**step)
                v_hat = v[index] / (1.0 - beta2**step)
                param -= learning_rate * m_hat / (np.sqrt(v_hat) + eps)

        accuracy = evaluate(x_test, test_labels, w1, b1, w2, b2)
        font_accuracy = (
            evaluate(x_font, font_labels, w1, b1, w2, b2) if font_images.shape[0] else 0.0
        )
        score = 0.6 * accuracy + 0.4 * font_accuracy
        elapsed = time.perf_counter() - started
        print(
            f"epoch {epoch}/{epochs}  loss={total_loss / batches:.4f}  "
            f"mnist={accuracy:.4f}  font_pool={font_accuracy:.4f}  ({elapsed:.1f}s)",
            flush=True,
        )
        if score >= best_score:
            best_score = score
            best_accuracy = accuracy
            best_font_accuracy = font_accuracy
            best = {name: value.copy() for name, value in zip(("W1", "b1", "W2", "b2"), params)}

    return best, best_accuracy, best_font_accuracy


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--data-dir",
        type=Path,
        required=True,
        help="directory holding the four MNIST .gz files",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=Path(__file__).resolve().parent.parent / "models" / "digit_mlp_v1.npz",
    )
    parser.add_argument("--epochs", type=int, default=10)
    parser.add_argument("--hidden", type=int, default=96)
    parser.add_argument("--font-variants", type=int, default=40)
    parser.add_argument("--seed", type=int, default=20261216)
    args = parser.parse_args()

    for name in TRAIN_FILES + TEST_FILES:
        path = args.data_dir / name
        if not path.is_file():
            raise SystemExit(f"missing MNIST file: {path}")
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        if digest != MNIST_SHA256[name]:
            raise SystemExit(f"unexpected sha256 for {path.name}: {digest}")

    train_images = load_images(args.data_dir / TRAIN_FILES[0])
    train_labels = load_labels(args.data_dir / TRAIN_FILES[1])
    test_images = load_images(args.data_dir / TEST_FILES[0])
    test_labels = load_labels(args.data_dir / TEST_FILES[1])
    rng = np.random.default_rng(args.seed + 1)
    font_images, font_labels = build_font_pool(rng, per_font_digit=args.font_variants)

    best, accuracy, font_accuracy = train(
        train_images,
        train_labels,
        test_images,
        test_labels,
        font_images,
        font_labels,
        epochs=args.epochs,
        hidden=args.hidden,
        seed=args.seed,
    )
    args.output.parent.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(
        args.output,
        W1=best["W1"],
        b1=best["b1"],
        W2=best["W2"],
        b2=best["b2"],
        version=np.array("digit-mlp-v1"),
        hidden=np.array(args.hidden, dtype=np.int32),
        test_accuracy=np.array(accuracy, dtype=np.float32),
        font_pool_accuracy=np.array(font_accuracy, dtype=np.float32),
    )
    print(
        f"saved {args.output} ({args.output.stat().st_size} bytes), "
        f"mnist test accuracy {accuracy:.4f}, font pool accuracy {font_accuracy:.4f}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
