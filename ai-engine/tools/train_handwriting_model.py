r"""Train the local Burmese handwriting line model offline (D51).

The shipped `models/handwriting_line_v1.npz` is bootstrapped only from synthetic lines
rendered with system Myanmar fonts (Pillow without `raqm` shaping) and can be fine-tuned
from an administrator-approved D50 training-pool export. It never trains at runtime and
never touches the D17/D20 evaluation corpus. Synthetic-font accuracy is not real
handwriting accuracy; real accuracy must be measured on labelled production samples.

Usage (from `ai-engine/`):

    ..\.venv\Scripts\python.exe tools\train_handwriting_model.py
    ..\.venv\Scripts\python.exe tools\train_handwriting_model.py --pool approved.zip
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
import zipfile
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from pipeline.handwriting import (
    WINDOW_HEIGHT,
    WINDOW_PIXELS,
    WINDOW_WIDTH,
    line_to_features,
    line_windows,
)

MYANMAR_WORDS = (
    "??????????",
    "??????",
    "??????????",
    "??????????",
    "????????",
    "???",
    "?????????",
    "??????",
    "???????",
    "???????",
    "??????????",
    "????????",
    "?????",
    "???????",
    "???????",
    "???????",
    "??????",
    "??????????",
    "???",
    "??????",
    "??????????",
    "???????????",
    "????",
    "?????",
    "??????",
    "????????",
)
VOCABULARY = ("",) + tuple(
    sorted({character for word in MYANMAR_WORDS for character in word})
)
FONT_NAMES = (
    "mmrtext.ttf",
    "mmrtextb.ttf",
    "Pyidaungsu-2.5.3_Regular.ttf",
    "Pyidaungsu-2.5.3_Bold.ttf",
)


def discover_fonts() -> list[Path]:
    """Find installed Myanmar-capable fonts for synthetic rendering (no downloads)."""
    folders = [
        Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts",
        Path("/usr/share/fonts/truetype"),
        Path("/usr/share/fonts"),
        Path("/Library/Fonts"),
    ]
    found: list[Path] = []
    for folder in folders:
        if not folder.is_dir():
            continue
        for name in FONT_NAMES:
            candidate = folder / name
            if candidate.is_file() and candidate not in found:
                found.append(candidate)
        try:
            for candidate in folder.rglob("*.ttf"):
                lowered = candidate.name.lower()
                if any(
                    token in lowered
                    for token in ("mmrtext", "pyidaungsu", "padauk", "myanmar")
                ) and candidate not in found:
                    found.append(candidate)
        except OSError:
            continue
    return found


def render_line(
    text: str,
    font_path: str | Path,
    *,
    height: int = WINDOW_HEIGHT,
    seed: int | None = None,
) -> np.ndarray:
    """Render one synthetic text line with fixed half-height glyph cells.

    Characters sit in `round(height/2)`-wide cells so at canonical height 32 each cell is
    16 px wide and the 16x32 sliding windows with stride 8 line up one character centre
    per two windows. This is a bootstrap fixture format, not a claim about real forms.
    """
    if not text:
        raise ValueError("text must not be empty")
    rng = np.random.default_rng(seed)
    cell_width = max(4, round(height * 0.5))
    width = cell_width * len(text)
    background = int(rng.integers(238, 255))
    canvas = Image.new("L", (width, height), background)
    draw = ImageDraw.Draw(canvas)
    font_size = max(8, round(height * 0.78))
    try:
        font = ImageFont.truetype(str(font_path), size=font_size)
    except OSError as exc:
        raise ValueError(f"cannot load font {font_path}: {exc}") from exc
    for index, character in enumerate(text):
        center_x = index * cell_width + cell_width / 2.0 + float(rng.uniform(-0.8, 0.8))
        center_y = height / 2.0 + float(rng.uniform(-0.8, 0.8))
        draw.text(
            (center_x, center_y),
            character,
            fill=int(rng.integers(15, 75)),
            font=font,
            anchor="mm",
        )
    array = np.asarray(canvas, dtype=np.uint8).copy()
    if float(rng.random()) < 0.5:
        angle = float(rng.uniform(-1.2, 1.2))
        if abs(angle) > 0.05:
            matrix = cv2.getRotationMatrix2D(
                (width / 2.0, height / 2.0), angle, 1.0
            )
            array = cv2.warpAffine(
                array,
                matrix,
                (width, height),
                flags=cv2.INTER_LINEAR,
                borderMode=cv2.BORDER_CONSTANT,
                borderValue=background,
            )
    return array


def _window_labels(text: str, vocabulary: list[str] | tuple[str, ...]) -> list[int]:
    indexes = {character: index for index, character in enumerate(vocabulary)}
    labels: list[int] = []
    for position, character in enumerate(text):
        labels.append(indexes[character])
        if position < len(text) - 1:
            labels.append(0)
    return labels


def _line_examples(
    gray: np.ndarray, text: str, vocabulary: list[str] | tuple[str, ...]
) -> tuple[np.ndarray, np.ndarray]:
    features = line_to_features(gray)
    windows = line_windows(features)
    labels = np.asarray(_window_labels(text, vocabulary), dtype=np.int64)
    if labels.shape[0] != windows.shape[0]:
        raise ValueError(
            f"window/label mismatch for {text!r}: {windows.shape[0]} vs {labels.shape[0]}"
        )
    return windows, labels


def build_synthetic_dataset(
    fonts: list[Path],
    words: tuple[str, ...] = MYANMAR_WORDS,
    *,
    variants: int = 3,
    seed: int = 20261218,
) -> tuple[np.ndarray, np.ndarray, int]:
    rng = np.random.default_rng(seed)
    windows: list[np.ndarray] = []
    labels: list[np.ndarray] = []
    line_count = 0
    for word in words:
        for font in fonts:
            for _ in range(variants):
                gray = render_line(word, font, seed=int(rng.integers(0, 2**31 - 1)))
                x, y = _line_examples(gray, word, VOCABULARY)
                windows.append(x)
                labels.append(y)
                line_count += 1
    # Explicit blank windows teach the blank class (index 0).
    blank = np.zeros((64, WINDOW_PIXELS), dtype=np.float32)
    noisy = rng.uniform(0.0, 0.08, size=(64, WINDOW_PIXELS)).astype(np.float32)
    windows.extend([blank, noisy])
    labels.extend(
        [
            np.zeros(blank.shape[0], dtype=np.int64),
            np.zeros(noisy.shape[0], dtype=np.int64),
        ]
    )
    return np.concatenate(windows), np.concatenate(labels), line_count


def build_pool_dataset(
    pool_zip: str | Path,
    *,
    vocabulary: list[str] | tuple[str, ...] = VOCABULARY,
) -> tuple[np.ndarray, np.ndarray, int]:
    """Read approved D50 handwriting samples from an admin export ZIP."""
    known = set(vocabulary)
    windows: list[np.ndarray] = []
    labels: list[np.ndarray] = []
    lines = 0
    with zipfile.ZipFile(pool_zip) as archive:
        manifest_name = "manifest.jsonl"
        if manifest_name not in archive.namelist():
            raise ValueError("training export has no manifest.jsonl")
        for raw_line in archive.read(manifest_name).decode("utf-8").splitlines():
            if not raw_line.strip():
                continue
            item = json.loads(raw_line)
            if item.get("kind") != "handwriting":
                continue
            text = str(item.get("label", ""))
            crop_name = str(item.get("crop", ""))
            if not text or not crop_name or crop_name not in archive.namelist():
                continue
            if any(character not in known for character in text):
                continue
            data = np.frombuffer(archive.read(crop_name), dtype=np.uint8)
            gray = cv2.imdecode(data, cv2.IMREAD_GRAYSCALE)
            if gray is None or gray.size == 0:
                continue
            # Align the crop to the synthetic cell grid for fine-tuning.
            target_width = max(1, WINDOW_HEIGHT // 2) * len(text)
            resized = cv2.resize(
                gray, (target_width, WINDOW_HEIGHT), interpolation=cv2.INTER_AREA
            )
            try:
                x, y = _line_examples(resized, text, vocabulary)
            except ValueError:
                continue
            windows.append(x)
            labels.append(y)
            lines += 1
    if not windows:
        return np.zeros((0, WINDOW_PIXELS), dtype=np.float32), np.zeros((0,), dtype=np.int64), 0
    return np.concatenate(windows), np.concatenate(labels), lines


def softmax(logits: np.ndarray) -> np.ndarray:
    shifted = logits - logits.max(axis=1, keepdims=True)
    exp = np.exp(shifted)
    return exp / exp.sum(axis=1, keepdims=True)


def train_model(
    x: np.ndarray,
    y: np.ndarray,
    *,
    classes: int,
    hidden: int = 64,
    epochs: int = 8,
    batch: int = 128,
    seed: int = 20261218,
    learning_rate: float = 4e-3,
) -> tuple[dict[str, np.ndarray], dict[str, float]]:
    rng = np.random.default_rng(seed)
    w1 = rng.normal(0.0, np.sqrt(2.0 / WINDOW_PIXELS), (WINDOW_PIXELS, hidden)).astype(
        np.float32
    )
    b1 = np.zeros(hidden, dtype=np.float32)
    w2 = rng.normal(0.0, np.sqrt(2.0 / hidden), (hidden, classes)).astype(np.float32)
    b2 = np.zeros(classes, dtype=np.float32)
    params = [w1, b1, w2, b2]
    m = [np.zeros_like(param) for param in params]
    v = [np.zeros_like(param) for param in params]
    beta1, beta2, eps = 0.9, 0.999, 1e-8
    step = 0
    order = np.arange(x.shape[0])
    last_accuracy = 0.0
    for epoch in range(1, epochs + 1):
        started = time.perf_counter()
        rng.shuffle(order)
        correct = 0
        for start in range(0, x.shape[0], batch):
            indices = order[start : start + batch]
            features = x[indices]
            targets = y[indices]
            hidden_act = np.maximum(0.0, features @ w1 + b1)
            logits = hidden_act @ w2 + b2
            probs = softmax(logits)
            correct += int((probs.argmax(axis=1) == targets).sum())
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
        last_accuracy = correct / max(1, x.shape[0])
        elapsed = time.perf_counter() - started
        print(
            f"epoch {epoch}/{epochs}  window_accuracy={last_accuracy:.4f}  ({elapsed:.1f}s)",
            flush=True,
        )
    return (
        {"W1": w1, "b1": b1, "W2": w2, "b2": b2},
        {"window_accuracy": round(last_accuracy, 4), "windows": int(x.shape[0])},
    )


def save_model(
    output: str | Path,
    weights: dict[str, np.ndarray],
    vocabulary: list[str] | tuple[str, ...],
    *,
    metrics: dict[str, float],
    hidden: int,
) -> None:
    target = Path(output)
    target.parent.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(
        target,
        W1=weights["W1"],
        b1=weights["b1"],
        W2=weights["W2"],
        b2=weights["b2"],
        vocab=np.asarray(list(vocabulary)),
        version=np.array("handwriting-line-v1"),
        hidden=np.array(hidden, dtype=np.int32),
        window_width=np.array(WINDOW_WIDTH, dtype=np.int32),
        window_height=np.array(WINDOW_HEIGHT, dtype=np.int32),
        window_accuracy=np.array(metrics.get("window_accuracy", 0.0), dtype=np.float32),
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--output",
        type=Path,
        default=ROOT / "models" / "handwriting_line_v1.npz",
    )
    parser.add_argument("--epochs", type=int, default=8)
    parser.add_argument("--hidden", type=int, default=64)
    parser.add_argument("--variants", type=int, default=3)
    parser.add_argument("--seed", type=int, default=20261218)
    parser.add_argument("--pool", type=Path, default=None, help="approved D50 export ZIP")
    args = parser.parse_args(argv)
    fonts = discover_fonts()
    if not fonts:
        print("error: no Myanmar-capable system fonts found", file=sys.stderr)
        return 2
    print(f"fonts: {', '.join(font.name for font in fonts)}", flush=True)
    x, y, lines = build_synthetic_dataset(
        fonts, variants=args.variants, seed=args.seed
    )
    print(f"synthetic dataset: {lines} lines, {x.shape[0]} windows", flush=True)
    if args.pool is not None:
        px, py, pooled = build_pool_dataset(args.pool)
        print(f"approved pool: {pooled} lines, {px.shape[0]} windows", flush=True)
        if px.shape[0]:
            x = np.concatenate([x, px])
            y = np.concatenate([y, py])
    weights, metrics = train_model(
        x,
        y,
        classes=len(VOCABULARY),
        hidden=args.hidden,
        epochs=args.epochs,
        seed=args.seed,
    )
    save_model(args.output, weights, VOCABULARY, metrics=metrics, hidden=args.hidden)
    print(
        f"saved {args.output} ({args.output.stat().st_size} bytes), "
        f"window accuracy {metrics['window_accuracy']:.4f} "
        "(synthetic bootstrap only; not real-handwriting accuracy)"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
