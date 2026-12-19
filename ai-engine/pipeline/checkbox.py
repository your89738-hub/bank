"""Checkbox reading for fixed-vocabulary template groups (D18, D48, D51).

The ink threshold and confidence scale come from the active checkbox calibration
artifact in the model registry, so recalibration means shipping/approving a new versioned
JSON file instead of editing code. The shipped `checkbox_calibration_v1.json` keeps the
D46 defaults until labelled samples are available.
"""

from __future__ import annotations

import json
import math
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any

import numpy as np

from pipeline.digits import crop_box
from pipeline.model_registry import RegistryError, resolve_active_path
from pipeline.segmentation import extract_ink_mask
from pipeline.template import FieldDef

INK_THRESHOLD = 0.03
INK_SCALE = 0.02
AMBIGUOUS_CONFIDENCE_FACTOR = 0.35
AMBIGUOUS_CONFIDENCE_FLOOR = 0.05
MIN_COMPONENT_RATIO = 0.004


class CheckboxCalibrationError(ValueError):
    """The checkbox calibration artifact is missing or malformed."""


@dataclass(frozen=True)
class CheckboxCalibration:
    version: str
    ink_threshold: float = INK_THRESHOLD
    ink_scale: float = INK_SCALE
    ambiguous_confidence_factor: float = AMBIGUOUS_CONFIDENCE_FACTOR
    ambiguous_confidence_floor: float = AMBIGUOUS_CONFIDENCE_FLOOR
    min_component_ratio: float = MIN_COMPONENT_RATIO

    def as_dict(self) -> dict[str, object]:
        return {
            "version": self.version,
            "ink_threshold": self.ink_threshold,
            "ink_scale": self.ink_scale,
            "ambiguous_confidence_factor": self.ambiguous_confidence_factor,
            "ambiguous_confidence_floor": self.ambiguous_confidence_floor,
            "min_component_ratio": self.min_component_ratio,
        }


DEFAULT_CALIBRATION = CheckboxCalibration(version="checkbox-calibration-v1")


def parse_calibration(data: Any) -> CheckboxCalibration:
    if not isinstance(data, dict):
        raise CheckboxCalibrationError("calibration root must be a JSON object")
    version = data.get("version")
    if not isinstance(version, str) or not version.strip():
        raise CheckboxCalibrationError("calibration version is required")
    try:
        threshold = float(data.get("ink_threshold", INK_THRESHOLD))
        scale = float(data.get("ink_scale", INK_SCALE))
        factor = float(
            data.get("ambiguous_confidence_factor", AMBIGUOUS_CONFIDENCE_FACTOR)
        )
        floor = float(
            data.get("ambiguous_confidence_floor", AMBIGUOUS_CONFIDENCE_FLOOR)
        )
        component_ratio = float(data.get("min_component_ratio", MIN_COMPONENT_RATIO))
    except (TypeError, ValueError) as exc:
        raise CheckboxCalibrationError("calibration values must be numbers") from exc
    values = (threshold, scale, factor, floor, component_ratio)
    if not all(math.isfinite(value) for value in values):
        raise CheckboxCalibrationError("calibration values must be finite")
    if threshold <= 0.0 or scale <= 0.0:
        raise CheckboxCalibrationError("ink threshold and scale must be positive")
    if not 0.0 <= factor <= 1.0 or not 0.0 <= floor <= factor:
        raise CheckboxCalibrationError("ambiguous confidence bounds are invalid")
    if not 0.0 <= component_ratio < 1.0:
        raise CheckboxCalibrationError("min_component_ratio is out of range")
    return CheckboxCalibration(
        version=version.strip(),
        ink_threshold=threshold,
        ink_scale=scale,
        ambiguous_confidence_factor=factor,
        ambiguous_confidence_floor=floor,
        min_component_ratio=component_ratio,
    )


def load_calibration(path: str | Path) -> CheckboxCalibration:
    source = Path(path)
    if not source.is_file():
        raise CheckboxCalibrationError(f"checkbox calibration not found: {source}")
    try:
        data = json.loads(source.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise CheckboxCalibrationError(
            f"cannot read checkbox calibration {source}: {exc}"
        ) from exc
    return parse_calibration(data)


@lru_cache(maxsize=4)
def _load_active_calibration(path_str: str) -> CheckboxCalibration:
    return load_calibration(path_str)


def active_calibration() -> CheckboxCalibration:
    """Load the integrity-checked active calibration from the model registry."""
    try:
        path = resolve_active_path("checkbox")
    except RegistryError as exc:
        raise CheckboxCalibrationError(str(exc)) from exc
    return _load_active_calibration(str(path))


def save_calibration(calibration: CheckboxCalibration, path: str | Path) -> None:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    payload = calibration.as_dict()
    payload.update(
        {
            "ink_threshold": round(calibration.ink_threshold, 6),
            "ink_scale": round(calibration.ink_scale, 6),
            "ambiguous_confidence_factor": round(
                calibration.ambiguous_confidence_factor, 6
            ),
            "ambiguous_confidence_floor": round(
                calibration.ambiguous_confidence_floor, 6
            ),
            "min_component_ratio": round(calibration.min_component_ratio, 6),
        }
    )
    target.write_bytes(
        (json.dumps(payload, indent=2, ensure_ascii=False) + "\n").encode("utf-8")
    )


@dataclass(frozen=True)
class CheckboxOptionReading:
    value: str
    marked: bool
    score: float
    ink_ratio: float
    ink_pixels: int

    def as_dict(self) -> dict[str, object]:
        return {
            "value": self.value,
            "marked": self.marked,
            "score": round(self.score, 4),
            "ink_ratio": round(self.ink_ratio, 4),
            "ink_pixels": self.ink_pixels,
        }


@dataclass(frozen=True)
class CheckboxReading:
    value: str | None
    confidence: float
    options: tuple[CheckboxOptionReading, ...]
    ambiguous: bool

    def as_dict(self) -> dict[str, object]:
        return {
            "value": self.value,
            "confidence": round(self.confidence, 4),
            "ambiguous": self.ambiguous,
            "options": [option.as_dict() for option in self.options],
        }


def _sigmoid(value: float) -> float:
    if value >= 0:
        return 1.0 / (1.0 + float(np.exp(-value)))
    exp = float(np.exp(value))
    return exp / (1.0 + exp)


def read_checkbox_group(
    canonical: np.ndarray,
    field: FieldDef,
    *,
    calibration: CheckboxCalibration | None = None,
) -> CheckboxReading:
    resolved = calibration if calibration is not None else active_calibration()
    options: list[CheckboxOptionReading] = []
    for value, box in field.options:
        roi = crop_box(canonical, box)
        if roi.size == 0:
            ratio = 0.0
            pixels = 0
        else:
            ink = extract_ink_mask(
                roi, min_component_ratio=resolved.min_component_ratio
            )
            ratio = ink.ink_ratio
            pixels = ink.ink_pixels
        score = _sigmoid((ratio - resolved.ink_threshold) / resolved.ink_scale)
        marked = ratio >= resolved.ink_threshold
        options.append(
            CheckboxOptionReading(
                value=value,
                marked=marked,
                score=score,
                ink_ratio=ratio,
                ink_pixels=pixels,
            )
        )

    marked_options = [option for option in options if option.marked]
    if not marked_options:
        return CheckboxReading(value=None, confidence=0.0, options=tuple(options), ambiguous=False)
    if len(marked_options) == 1:
        chosen = marked_options[0]
        return CheckboxReading(
            value=chosen.value,
            confidence=chosen.score,
            options=tuple(options),
            ambiguous=False,
        )

    ordered = sorted(marked_options, key=lambda option: option.ink_ratio, reverse=True)
    chosen = ordered[0]
    other = ordered[1]
    confidence = max(
        resolved.ambiguous_confidence_floor,
        resolved.ambiguous_confidence_factor * (1.0 - abs(chosen.score - other.score)),
    )
    return CheckboxReading(
        value=chosen.value,
        confidence=confidence,
        options=tuple(options),
        ambiguous=True,
    )
