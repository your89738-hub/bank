"""Smoke-test the active (or explicitly given) local handwriting recognizer.

Run from the repository root or `backend/` in the deployed container:

    python scripts/smoke-handwriting.py
    python scripts/smoke-handwriting.py --model /path/model.onnx --vocabulary /path/model.onnx.vocab.json

It renders a synthetic ink line in memory (no customer data), runs one inference and
prints a JSON summary. It never prints the model path if it contains secrets and never
uploads anything.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parent.parent
AI_ENGINE = ROOT / "ai-engine"
if str(AI_ENGINE) not in sys.path:
    sys.path.insert(0, str(AI_ENGINE))


def synthetic_line() -> np.ndarray:
    image = np.full((48, 192), 250, dtype=np.uint8)
    cv2.putText(
        image,
        "Test A1",
        (8, 34),
        cv2.FONT_HERSHEY_SIMPLEX,
        1.0,
        20,
        2,
        cv2.LINE_AA,
    )
    return image


def build_recognizer(model: Path | None, vocabulary: Path | None) -> Any:
    if model is None:
        from pipeline.handwriting import active_recognizer

        return active_recognizer()
    if model.suffix.lower() == ".onnx":
        from pipeline.handwriting_onnx import OnnxHandwritingRecognizer

        if vocabulary is None:
            raise ValueError("--vocabulary is required for an ONNX model")
        return OnnxHandwritingRecognizer(model, vocabulary)
    from pipeline.handwriting import HandwritingRecognizer

    return HandwritingRecognizer(model)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", type=Path, default=None)
    parser.add_argument("--vocabulary", type=Path, default=None)
    parser.add_argument("--image", type=Path, default=None)
    args = parser.parse_args(argv)
    try:
        if args.image is not None:
            image = cv2.imread(str(args.image), cv2.IMREAD_GRAYSCALE)
            if image is None or image.size == 0:
                raise ValueError("cannot decode smoke-test image")
        else:
            image = synthetic_line()
        recognizer = build_recognizer(args.model, args.vocabulary)
        reading = recognizer.recognize_line(image)
        if not np.isfinite(reading.confidence) or reading.ink_pixels < 0:
            raise ValueError("recognizer returned invalid ink/confidence values")
        payload = {
            "version": str(recognizer.version),
            "vocabulary_size": len(recognizer.vocabulary),
            "text": reading.text,
            "confidence": reading.confidence,
            "windows": reading.windows,
            "ink_pixels": reading.ink_pixels,
        }
        print(json.dumps(payload, ensure_ascii=False))
        return 0
    except Exception as exc:  # noqa: BLE001 - smoke output must not leak secrets
        print(f"error: handwriting smoke test failed ({type(exc).__name__})", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
