"""Digit cell segmentation and the local MNIST-trained digit classifier."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np

from pipeline.model_registry import RegistryError, resolve_active_path
from pipeline.segmentation import InkResult, extract_ink_mask
from pipeline.template import Box, FieldDef

DEFAULT_MODEL_PATH = Path(__file__).resolve().parent.parent / "models" / "digit_mlp_v1.npz"

# A digit cell below either bound is surfaced as a low-confidence warning (D46).
LOW_CELL_CONFIDENCE = 0.80
LOW_CELL_MARGIN = 0.20


class ModelError(ValueError):
    """The digit model artifact is missing or malformed."""


@dataclass(frozen=True)
class DigitCellReading:
    empty: bool
    digit: int | None
    confidence: float
    ink_ratio: float
    bbox: tuple[int, int, int, int] | None = None
    margin: float = 0.0

    def as_dict(self) -> dict[str, object]:
        return {
            "empty": self.empty,
            "digit": self.digit,
            "confidence": round(self.confidence, 4),
            "margin": round(self.margin, 4),
            "ink_ratio": round(self.ink_ratio, 4),
            "bbox": list(self.bbox) if self.bbox is not None else None,
        }


@dataclass(frozen=True)
class DigitFieldReading:
    cells: tuple[DigitCellReading, ...]
    digits: str | None
    confidence: float
    has_ink: bool
    gap: bool

    @property
    def low_confidence(self) -> bool:
        return any(
            not cell.empty
            and cell.digit is not None
            and (cell.confidence < LOW_CELL_CONFIDENCE or cell.margin < LOW_CELL_MARGIN)
            for cell in self.cells
        )

    def as_dict(self) -> dict[str, object]:
        return {
            "digits": self.digits,
            "confidence": round(self.confidence, 4),
            "has_ink": self.has_ink,
            "gap": self.gap,
            "cells": [cell.as_dict() for cell in self.cells],
        }


class DigitClassifier:
    """Small 784-96-10 ReLU MLP evaluated with NumPy (no training at runtime)."""

    def __init__(self, path: str | Path | None = None) -> None:
        if path is not None:
            source = Path(path)
        else:
            try:
                source = resolve_active_path("digit")
            except RegistryError as exc:
                raise ModelError(f"digit model could not be resolved: {exc}") from exc
        if not source.is_file():
            raise ModelError(f"digit model not found: {source}")
        try:
            with np.load(source, allow_pickle=False) as data:
                self.w1 = np.asarray(data["W1"], dtype=np.float32)
                self.b1 = np.asarray(data["b1"], dtype=np.float32)
                self.w2 = np.asarray(data["W2"], dtype=np.float32)
                self.b2 = np.asarray(data["b2"], dtype=np.float32)
                self.version = str(data["version"]) if "version" in data else "unknown"
        except (OSError, KeyError, ValueError) as exc:
            raise ModelError(f"cannot load digit model {source}: {exc}") from exc
        if (
            self.w1.ndim != 2
            or self.w1.shape[0] != 784
            or self.b1.shape != (self.w1.shape[1],)
            or self.w2.shape != (self.w1.shape[1], 10)
            or self.b2.shape != (10,)
        ):
            raise ModelError("digit model has unexpected tensor shapes")

    def predict_proba(self, normalized: np.ndarray) -> np.ndarray:
        x = np.asarray(normalized, dtype=np.float32).reshape(1, 784)
        hidden = np.maximum(0.0, x @ self.w1 + self.b1)
        logits = hidden @ self.w2 + self.b2
        shifted = logits - logits.max(axis=1, keepdims=True)
        exp = np.exp(shifted)
        return exp / exp.sum(axis=1, keepdims=True)

    def predict(self, normalized: np.ndarray) -> tuple[int, float]:
        probabilities = self.predict_proba(normalized)[0]
        index = int(np.argmax(probabilities))
        return index, float(probabilities[index])


def _mnist_canvas(ink: InkResult) -> np.ndarray | None:
    if ink.bbox is None:
        return None
    x0, y0, x1, y1 = ink.bbox
    crop = ink.mask[y0:y1, x0:x1]
    if crop.size == 0:
        return None
    crop_h, crop_w = crop.shape
    if crop_h >= crop_w:
        new_h = 20
        new_w = max(1, round(crop_w * 20.0 / crop_h))
    else:
        new_w = 20
        new_h = max(1, round(crop_h * 20.0 / crop_w))
    resized = cv2.resize(crop, (new_w, new_h), interpolation=cv2.INTER_AREA)
    canvas = np.zeros((28, 28), dtype=np.float32)
    top = (28 - new_h) // 2
    left = (28 - new_w) // 2
    canvas[top : top + new_h, left : left + new_w] = resized.astype(np.float32)
    mass = float(canvas.sum())
    if mass > 0:
        ys, xs = np.nonzero(canvas)
        weights = canvas[ys, xs]
        center_x = float((xs * weights).sum() / weights.sum())
        center_y = float((ys * weights).sum() / weights.sum())
        shift_x = 14.0 - center_x
        shift_y = 14.0 - center_y
        matrix = np.float32([[1, 0, shift_x], [0, 1, shift_y]])
        canvas = cv2.warpAffine(
            canvas,
            matrix,
            (28, 28),
            flags=cv2.INTER_LINEAR,
            borderMode=cv2.BORDER_CONSTANT,
            borderValue=0.0,
        )
    return np.clip(canvas / 255.0, 0.0, 1.0)


def read_digit_cell(roi: np.ndarray, classifier: DigitClassifier) -> DigitCellReading:
    ink = extract_ink_mask(roi)
    if ink.bbox is None:
        return DigitCellReading(empty=True, digit=None, confidence=0.0, ink_ratio=0.0)
    x0, y0, x1, y1 = ink.bbox
    box_w = x1 - x0
    box_h = y1 - y0
    min_pixels = max(10, round(0.010 * ink.width * ink.height))
    has_shape = (
        ink.ink_pixels >= min_pixels
        and box_h >= 0.20 * ink.height
        and box_w >= 0.06 * ink.width
    )
    if not has_shape:
        return DigitCellReading(
            empty=True,
            digit=None,
            confidence=0.0,
            ink_ratio=ink.ink_ratio,
            bbox=ink.bbox,
        )
    canvas = _mnist_canvas(ink)
    if canvas is None:
        return DigitCellReading(
            empty=True,
            digit=None,
            confidence=0.0,
            ink_ratio=ink.ink_ratio,
            bbox=ink.bbox,
        )
    probabilities = classifier.predict_proba(canvas)[0]
    top = int(np.argmax(probabilities))
    confidence = float(probabilities[top])
    others = np.delete(probabilities, top)
    second = float(np.max(others)) if others.size else 0.0
    return DigitCellReading(
        empty=False,
        digit=top,
        confidence=confidence,
        ink_ratio=ink.ink_ratio,
        bbox=ink.bbox,
        margin=max(0.0, confidence - second),
    )


def crop_box(gray: np.ndarray, box: Box) -> np.ndarray:
    height, width = gray.shape
    x0 = max(0, min(width, box.x))
    y0 = max(0, min(height, box.y))
    x1 = max(x0, min(width, box.x2))
    y1 = max(y0, min(height, box.y2))
    return gray[y0:y1, x0:x1]


def read_digit_field(
    canonical: np.ndarray,
    field: FieldDef,
    classifier: DigitClassifier,
) -> DigitFieldReading:
    cells: list[DigitCellReading] = []
    for cell_box in field.cells:
        roi = crop_box(canonical, cell_box)
        if roi.size == 0:
            cells.append(DigitCellReading(empty=True, digit=None, confidence=0.0, ink_ratio=0.0))
        else:
            cells.append(read_digit_cell(roi, classifier))

    non_empty = [cell for cell in cells if not cell.empty and cell.digit is not None]
    has_ink = bool(non_empty)
    if not has_ink:
        return DigitFieldReading(cells=tuple(cells), digits=None, confidence=0.0, has_ink=False, gap=False)
    digits = "".join(str(cell.digit) for cell in non_empty)
    confidence = float(np.mean([cell.confidence for cell in non_empty]))
    positions = [index for index, cell in enumerate(cells) if not cell.empty]
    filled_span = positions[-1] - positions[0] + 1
    gap = filled_span != len(positions)
    return DigitFieldReading(
        cells=tuple(cells),
        digits=digits,
        confidence=confidence,
        has_ink=True,
        gap=gap,
    )
