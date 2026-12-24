"""Export a saved CTC checkpoint to ONNX without retraining (offline, D51).

Needed when training finished but the ONNX export failed (for example a missing
`onnxscript` package in Colab) or when exporting a checkpoint copied from Drive.

Install the export extras first (in Colab):

    !pip install -q onnx onnxscript onnxruntime

Usage (from `ai-engine/`):

    python training/export_onnx.py --checkpoint /content/handwriting/line_ctc.pt \
        --output /content/handwriting/line_ctc.onnx
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def export_from_checkpoint(
    checkpoint_path: str | Path,
    output_path: str | Path,
    *,
    max_width: int | None = None,
) -> Path:
    import torch

    from training.train_ctc_recognizer import (
        CRNN,
        IMAGE_HEIGHT,
        VERSION,
        export_onnx,
    )

    source = Path(checkpoint_path)
    if not source.is_file():
        raise FileNotFoundError(f"checkpoint not found: {source}")
    checkpoint = torch.load(source, map_location="cpu", weights_only=False)
    if not isinstance(checkpoint, dict) or "state_dict" not in checkpoint:
        raise ValueError("checkpoint is missing state_dict")
    vocabulary = [str(item) for item in checkpoint.get("vocabulary", [])]
    if not vocabulary:
        raise ValueError("checkpoint is missing vocabulary")
    hidden = int(checkpoint.get("args", {}).get("hidden", 128))
    dropout = float(checkpoint.get("args", {}).get("dropout", 0.0))
    model = CRNN(classes=len(vocabulary), hidden=hidden, dropout=dropout)
    model.load_state_dict(checkpoint["state_dict"])
    model.eval()
    width = max_width or int(
        checkpoint.get("max_width") or checkpoint.get("args", {}).get("max_width", 512)
    )
    target = Path(output_path)
    try:
        export_onnx(model, target, width)
    except ModuleNotFoundError as exc:
        raise SystemExit(
            "ONNX export needs extra packages: pip install -q onnx onnxscript"
        ) from exc
    vocabulary_path = target.with_name(target.name + ".vocab.json")
    vocabulary_path.write_text(
        json.dumps(
            {
                "version": VERSION,
                "vocabulary": vocabulary,
                "height": IMAGE_HEIGHT,
                "max_width": width,
            },
            indent=2,
            ensure_ascii=False,
        )
        + "\n",
        encoding="utf-8",
    )
    print(f"exported ONNX to {target}")
    print(f"exported vocabulary to {vocabulary_path}")
    return target


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--checkpoint", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--max-width", type=int, default=None)
    args = parser.parse_args(argv)
    try:
        export_from_checkpoint(
            args.checkpoint, args.output, max_width=args.max_width
        )
    except (OSError, ValueError, SystemExit) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
