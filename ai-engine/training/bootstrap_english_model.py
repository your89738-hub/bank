"""Bootstrap an English handwriting line model from Latin system fonts (offline).

English handwriting is the same window geometry as the Myanmar recognizer: the
dictionary simply contains Latin characters. This script trains the compact NumPy MLP
on synthetic English words rendered with installed Latin fonts and saves a candidate
artifact. It is a **plumbing bootstrap only** - not a real handwriting accuracy claim.
For production English handwriting, train on real labelled samples with
`train_ctc_recognizer.py` (the BiLSTM CTC model handles word spaces better).

Usage (from `ai-engine/`):

    ..\\.venv\\Scripts\\python.exe training\\bootstrap_english_model.py \\
        --output D:\\temp\\english_handwriting_line_v1.npz
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from pipeline.handwriting import line_to_features, line_windows
from tools.train_handwriting_model import render_line, save_model, train_model

ENGLISH_WORDS = (
    "Aung",
    "Kyaw",
    "Thiri",
    "Mandalay",
    "Yangon",
    "Savings",
    "Current",
    "Manager",
    "Engineer",
    "Trading",
    "Company",
    "Street",
    "Ward",
    "Township",
    "Bank",
)
LATIN_FONT_NAMES = (
    "arial.ttf",
    "calibri.ttf",
    "times.ttf",
    "segoeui.ttf",
    "DejaVuSans.ttf",
    "LiberationSans-Regular.ttf",
    "NotoSans-Regular.ttf",
)
BLANK = ""


def discover_latin_fonts() -> list[Path]:
    """Find installed Latin-capable fonts (no downloads)."""
    folders = [
        Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts",
        Path("/usr/share/fonts/truetype/dejavu"),
        Path("/usr/share/fonts/truetype/liberation"),
        Path("/usr/share/fonts"),
        Path("/Library/Fonts"),
    ]
    found: list[Path] = []
    for folder in folders:
        if not folder.is_dir():
            continue
        for name in LATIN_FONT_NAMES:
            candidate = folder / name
            if candidate.is_file() and candidate not in found:
                found.append(candidate)
        try:
            for candidate in folder.rglob("*.ttf"):
                lowered = candidate.name.lower()
                if any(
                    token in lowered
                    for token in ("dejavu", "liberation", "noto", "arial", "times", "calibri")
                ) and candidate not in found:
                    found.append(candidate)
        except OSError:
            continue
    return found


def english_vocabulary(words: tuple[str, ...] = ENGLISH_WORDS) -> list[str]:
    """CTC vocabulary: blank at index 0, then every used character, then space."""
    characters = sorted({character for word in words for character in word if not character.isspace()})
    vocabulary = [BLANK, *characters]
    if " " not in vocabulary:
        vocabulary.append(" ")
    return vocabulary


def _window_labels(text: str, vocabulary: list[str]) -> list[int]:
    indexes = {character: index for index, character in enumerate(vocabulary)}
    labels: list[int] = []
    for position, character in enumerate(text):
        labels.append(indexes[character])
        if position < len(text) - 1:
            labels.append(0)
    return labels


def build_english_dataset(
    fonts: list[Path],
    words: tuple[str, ...] = ENGLISH_WORDS,
    *,
    variants: int = 3,
    vocabulary: list[str] | None = None,
    seed: int = 20261223,
) -> tuple[np.ndarray, np.ndarray, int]:
    """Render synthetic English lines into 16x32 windows with CTC labels."""
    if not fonts:
        raise ValueError("at least one Latin font is required")
    resolved = vocabulary or english_vocabulary(words)
    rng = np.random.default_rng(seed)
    windows: list[np.ndarray] = []
    labels: list[np.ndarray] = []
    lines = 0
    for word in words:
        # The per-window MLP cannot distinguish a space from a blank window; real
        # English training with spaces uses the BiLSTM CTC model.
        text = word.replace(" ", "")
        for font in fonts:
            for _ in range(variants):
                gray = render_line(text, font, seed=int(rng.integers(0, 2**31 - 1)))
                labels.append(np.asarray(_window_labels(text, resolved), dtype=np.int64))
                windows.append(line_windows(line_to_features(gray)))
                lines += 1
    blank = np.zeros((32, windows[0].shape[1]), dtype=np.float32)
    windows.append(blank)
    labels.append(np.zeros(blank.shape[0], dtype=np.int64))
    return np.concatenate(windows), np.concatenate(labels), lines


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True, help="candidate .npz path")
    parser.add_argument("--epochs", type=int, default=8)
    parser.add_argument("--hidden", type=int, default=64)
    parser.add_argument("--variants", type=int, default=3)
    parser.add_argument("--seed", type=int, default=20261223)
    args = parser.parse_args(argv)
    fonts = discover_latin_fonts()
    if not fonts:
        print("error: no Latin system fonts found", file=sys.stderr)
        return 2
    vocabulary = english_vocabulary()
    x, y, lines = build_english_dataset(
        fonts, variants=args.variants, vocabulary=vocabulary, seed=args.seed
    )
    print(f"English bootstrap: {lines} lines, {x.shape[0]} windows", flush=True)
    weights, metrics = train_model(
        x,
        y,
        classes=len(vocabulary),
        hidden=args.hidden,
        epochs=args.epochs,
        seed=args.seed,
    )
    save_model(args.output, weights, vocabulary, metrics=metrics, hidden=args.hidden)
    print(
        f"saved {args.output} ({args.output.stat().st_size} bytes), "
        f"window accuracy {metrics['window_accuracy']:.4f} "
        "(synthetic bootstrap only; not real English handwriting accuracy)"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
