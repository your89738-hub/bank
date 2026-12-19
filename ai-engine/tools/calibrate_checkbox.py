r"""Offline checkbox calibration artifact generator (D51).

Computes the ink density threshold and confidence parameters from marked/unmarked
checkbox crops and writes a versioned JSON file. The shipped
`models/checkbox_calibration_v1.json` keeps the D46 defaults because no calibrated real
samples exist yet; once an administrator approves enough D50 samples this tool can
produce a measured candidate for registry review.

Usage (from `ai-engine/`):

    ..\.venv\Scripts\python.exe tools\calibrate_checkbox.py \
        --export approved.zip --output models/checkbox_calibration_candidate.json
"""

from __future__ import annotations

import argparse
import json
import sys
import zipfile
from pathlib import Path
from typing import Any

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from pipeline.checkbox import (
    AMBIGUOUS_CONFIDENCE_FACTOR,
    AMBIGUOUS_CONFIDENCE_FLOOR,
    INK_SCALE,
    INK_THRESHOLD,
    MIN_COMPONENT_RATIO,
    CheckboxCalibration,
)
from pipeline.segmentation import extract_ink_mask


def ink_ratio_for_png(data: bytes) -> float | None:
    raw = np.frombuffer(data, dtype=np.uint8)
    gray = cv2.imdecode(raw, cv2.IMREAD_GRAYSCALE)
    if gray is None or gray.size == 0:
        return None
    return extract_ink_mask(gray, min_component_ratio=MIN_COMPONENT_RATIO).ink_ratio


def load_export_ratios(export_zip: str | Path) -> list[float]:
    ratios: list[float] = []
    with zipfile.ZipFile(export_zip) as archive:
        names = set(archive.namelist())
        if "manifest.jsonl" not in names:
            raise ValueError("training export has no manifest.jsonl")
        for line in archive.read("manifest.jsonl").decode("utf-8").splitlines():
            if not line.strip():
                continue
            item = json.loads(line)
            if item.get("kind") != "checkbox":
                continue
            crop = str(item.get("crop", ""))
            if crop not in names:
                continue
            ratio = ink_ratio_for_png(archive.read(crop))
            if ratio is not None:
                ratios.append(ratio)
    return ratios


def calibrate_ratios(
    positives: list[float],
    negatives: list[float] | None = None,
    *,
    version: str = "checkbox-calibration-v1",
) -> tuple[CheckboxCalibration, dict[str, Any]]:
    """Choose a threshold between marked/unmarked modes, never raising it blindly."""
    negatives = negatives or []
    threshold = INK_THRESHOLD
    scale = INK_SCALE
    if positives and negatives:
        low = max(negatives)
        high = min(positives)
        if high > low:
            threshold = round((low + high) / 2.0, 6)
            spread = float(np.mean(positives) - np.mean(negatives))
            scale = round(max(0.01, min(0.05, spread / 4.0)), 6)
    elif positives:
        lower = float(np.percentile(positives, 10))
        threshold = round(max(0.005, min(INK_THRESHOLD, lower / 2.0)), 6)
    calibration = CheckboxCalibration(
        version=version,
        ink_threshold=threshold,
        ink_scale=scale,
        ambiguous_confidence_factor=AMBIGUOUS_CONFIDENCE_FACTOR,
        ambiguous_confidence_floor=AMBIGUOUS_CONFIDENCE_FLOOR,
        min_component_ratio=MIN_COMPONENT_RATIO,
    )
    metrics = {
        "positive_samples": len(positives),
        "negative_samples": len(negatives),
        "mean_positive_ink": round(float(np.mean(positives)), 6) if positives else None,
        "mean_negative_ink": round(float(np.mean(negatives)), 6) if negatives else None,
        "source": "approved_pool" if positives else "default",
    }
    return calibration, metrics


def save_artifact(
    calibration: CheckboxCalibration, metrics: dict[str, Any], path: str | Path
) -> None:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    payload = calibration.as_dict()
    payload.update(metrics)
    target.write_bytes(
        (json.dumps(payload, indent=2, ensure_ascii=False) + "\n").encode("utf-8")
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--export", type=Path, default=None, help="approved export ZIP")
    parser.add_argument(
        "--negative-image", type=Path, action="append", default=[], help="unmarked PNG"
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=ROOT / "models" / "checkbox_calibration_candidate.json",
    )
    parser.add_argument("--version", default="checkbox-calibration-v1")
    args = parser.parse_args(argv)
    positives = load_export_ratios(args.export) if args.export is not None else []
    negatives: list[float] = []
    for path in args.negative_image:
        ratio = ink_ratio_for_png(path.read_bytes())
        if ratio is not None:
            negatives.append(ratio)
    calibration, metrics = calibrate_ratios(
        positives, negatives, version=args.version
    )
    save_artifact(calibration, metrics, args.output)
    print(
        f"saved {args.output}: threshold={calibration.ink_threshold} "
        f"scale={calibration.ink_scale} positives={metrics['positive_samples']} "
        f"negatives={metrics['negative_samples']}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
