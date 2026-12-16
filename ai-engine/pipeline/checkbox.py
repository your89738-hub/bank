"""Checkbox reading for the fixed-vocabulary account-type field (D18)."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from pipeline.digits import crop_box
from pipeline.segmentation import extract_ink_mask
from pipeline.template import FieldDef

INK_THRESHOLD = 0.03
INK_SCALE = 0.02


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


def read_checkbox_group(canonical: np.ndarray, field: FieldDef) -> CheckboxReading:
    options: list[CheckboxOptionReading] = []
    for value, box in field.options:
        roi = crop_box(canonical, box)
        if roi.size == 0:
            ratio = 0.0
            pixels = 0
        else:
            ink = extract_ink_mask(roi, min_component_ratio=0.004)
            ratio = ink.ink_ratio
            pixels = ink.ink_pixels
        score = _sigmoid((ratio - INK_THRESHOLD) / INK_SCALE)
        marked = ratio >= INK_THRESHOLD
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
    confidence = max(0.05, 0.35 * (1.0 - abs(chosen.score - other.score)))
    return CheckboxReading(
        value=chosen.value,
        confidence=confidence,
        options=tuple(options),
        ambiguous=True,
    )
