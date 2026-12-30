"""Local Burmese handwriting line suggester (D51, amending D18).

This is a deliberately small NumPy-only recogniser: the line crop is normalised to height
32, cut into overlapping 16x32 windows with stride 8, each window is scored by a compact
MLP and the window sequence is decoded with greedy CTC-style collapse. Suggestions are
only proposals for human verification; the backend adds `handwriting_suggested:<field>`
and mandatory verification warnings. No cloud API is called and accuracy is not claimed
until labelled production handwriting has been measured.
"""

from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Protocol

import cv2
import numpy as np

from pipeline.model_registry import RegistryError, resolve_active_model, resolve_active_path
from pipeline.segmentation import extract_ink_mask
from pipeline.template import Box, FieldDef

WINDOW_WIDTH = 16
WINDOW_HEIGHT = 32
WINDOW_STRIDE = 8
WINDOW_PIXELS = WINDOW_WIDTH * WINDOW_HEIGHT
MIN_INK_PIXELS = 12
MIN_INK_RATIO = 0.0015
MIN_SUGGESTION_CONFIDENCE = 0.50
DIFF_THRESHOLD = 40

# D51: selected free-text fields may receive a local handwriting suggestion. The backend
# keeps the same list in app/models/fields.py; NRC, phone, e-mail and number fields stay
# excluded because they have format rules or are machine-read.
HANDWRITING_FIELDS = (
    "full_name",
    "address",
    "father_name",
    "product_name",
    "permanent_address",
    "sector",
    "company_name",
    "designation",
    "minor_name",
    "minor_relationship",
    "nominee_name",
    "nominee_address",
    "nominee_relationship",
    "introducer_name",
    "introducer_2_name",
)


class HandwritingError(ValueError):
    """The handwriting model artifact is missing or malformed."""


class LineRecognizer(Protocol):
    """Minimal recognizer surface shared by the MLP and ONNX implementations."""

    version: str

    @property
    def vocabulary(self) -> list[str]: ...

    def recognize_line(self, gray: np.ndarray) -> HandwritingReading: ...


@dataclass(frozen=True)
class HandwritingReading:
    text: str
    confidence: float
    windows: int
    ink_pixels: int

    def as_dict(self) -> dict[str, object]:
        return {
            "text": self.text,
            "confidence": round(self.confidence, 4),
            "windows": self.windows,
            "ink_pixels": self.ink_pixels,
        }


def line_to_features(gray: np.ndarray) -> np.ndarray:
    """Normalise a grayscale line strip to height 32 and ink-positive features [0, 1]."""
    array = np.asarray(gray, dtype=np.uint8)
    if array.ndim != 2:
        raise HandwritingError("handwriting input must be a single grayscale channel")
    if array.size == 0:
        return np.zeros((WINDOW_HEIGHT, 1), dtype=np.float32)
    height, width = array.shape
    if height != WINDOW_HEIGHT:
        new_width = max(1, round(width * WINDOW_HEIGHT / height))
        array = cv2.resize(
            array, (new_width, WINDOW_HEIGHT), interpolation=cv2.INTER_AREA
        )
    values = array.astype(np.float32)
    background = max(float(np.percentile(values, 90)), 1.0)
    return np.clip((background - values) / background, 0.0, 1.0).astype(np.float32)


def line_windows(features: np.ndarray) -> np.ndarray:
    """Cut a height-32 feature strip into 16x32 windows with stride 8."""
    strip = np.asarray(features, dtype=np.float32)
    if strip.ndim != 2 or strip.shape[0] != WINDOW_HEIGHT:
        raise HandwritingError("feature strip must be height 32")
    width = strip.shape[1]
    if width < WINDOW_WIDTH:
        padded = np.zeros((WINDOW_HEIGHT, WINDOW_WIDTH), dtype=np.float32)
        padded[:, :width] = strip
        strip = padded
        width = WINDOW_WIDTH
    windows = []
    last_start = width - WINDOW_WIDTH
    starts = list(range(0, last_start + 1, WINDOW_STRIDE))
    if not starts or starts[-1] != last_start:
        starts.append(last_start)
    for start in starts:
        window = strip[:, start : start + WINDOW_WIDTH]
        windows.append(window.reshape(-1))
    return np.stack(windows).astype(np.float32)


def decode_windows(probabilities: np.ndarray, vocabulary: list[str]) -> tuple[str, float]:
    """Greedy collapse repeated window classes, then drop the blank class (index 0)."""
    glyphs: list[str] = []
    confidences: list[float] = []
    previous = -1
    for row in probabilities:
        index = int(np.argmax(row))
        probability = float(row[index])
        if index != previous:
            if index != 0 and index < len(vocabulary):
                glyphs.append(vocabulary[index])
                confidences.append(probability)
            previous = index
    if not glyphs:
        return "", 0.0
    return "".join(glyphs), float(np.mean(confidences))


class HandwritingRecognizer:
    """NumPy-only 512-hidden-vocabulary MLP over sliding 16x32 line windows."""

    def __init__(self, path: str | Path | None = None) -> None:
        if path is not None:
            source = Path(path)
        else:
            try:
                source = resolve_active_path("handwriting")
            except RegistryError as exc:
                raise HandwritingError(
                    f"handwriting model could not be resolved: {exc}"
                ) from exc
        if not source.is_file():
            raise HandwritingError(f"handwriting model not found: {source}")
        try:
            with np.load(source, allow_pickle=False) as data:
                self.w1 = np.asarray(data["W1"], dtype=np.float32)
                self.b1 = np.asarray(data["b1"], dtype=np.float32)
                self.w2 = np.asarray(data["W2"], dtype=np.float32)
                self.b2 = np.asarray(data["b2"], dtype=np.float32)
                raw_vocab = data["vocab"]
                self.vocabulary = [str(item) for item in raw_vocab.tolist()]
                self.version = str(data["version"]) if "version" in data else "unknown"
        except (OSError, KeyError, ValueError) as exc:
            raise HandwritingError(f"cannot load handwriting model {source}: {exc}") from exc
        if (
            self.w1.ndim != 2
            or self.w1.shape[0] != WINDOW_PIXELS
            or self.b1.shape != (self.w1.shape[1],)
            or self.w2.shape != (self.w1.shape[1], len(self.vocabulary))
            or self.b2.shape != (len(self.vocabulary),)
            or len(self.vocabulary) < 2
            or self.vocabulary[0] != ""
        ):
            raise HandwritingError("handwriting model has unexpected tensor shapes or vocabulary")

    def predict_proba(self, windows: np.ndarray) -> np.ndarray:
        features = np.asarray(windows, dtype=np.float32).reshape(-1, WINDOW_PIXELS)
        hidden = np.maximum(0.0, features @ self.w1 + self.b1)
        logits = hidden @ self.w2 + self.b2
        shifted = logits - logits.max(axis=1, keepdims=True)
        exp = np.exp(shifted)
        return exp / exp.sum(axis=1, keepdims=True)

    def recognize_line(self, gray: np.ndarray) -> HandwritingReading:
        features = line_to_features(gray)
        ink = features > 0.35
        ink_pixels = int(ink.sum())
        if ink_pixels < MIN_INK_PIXELS or ink_pixels / max(1, features.size) < MIN_INK_RATIO:
            return HandwritingReading(text="", confidence=0.0, windows=0, ink_pixels=ink_pixels)
        windows = line_windows(features)
        probabilities = self.predict_proba(windows)
        text, confidence = decode_windows(probabilities, self.vocabulary)
        return HandwritingReading(
            text=text,
            confidence=round(confidence, 4),
            windows=int(windows.shape[0]),
            ink_pixels=ink_pixels,
        )


@lru_cache(maxsize=2)
def _default_recognizer(path_str: str) -> HandwritingRecognizer:
    return HandwritingRecognizer(path_str)


@lru_cache(maxsize=2)
def _default_onnx_recognizer(
    path_str: str, vocabulary_str: str
) -> LineRecognizer:
    from pipeline.handwriting_onnx import OnnxHandwritingRecognizer

    return OnnxHandwritingRecognizer(path_str, vocabulary_str)


def active_recognizer() -> LineRecognizer:
    try:
        path, entry = resolve_active_model("handwriting")
    except RegistryError as exc:
        raise HandwritingError(str(exc)) from exc
    if path.suffix.lower() == ".onnx":
        vocabulary_path = entry.get("vocabulary_path")
        if not vocabulary_path:
            raise HandwritingError(
                "active ONNX handwriting model has no vocabulary_file in the registry"
            )
        return _default_onnx_recognizer(str(path), str(vocabulary_path))
    return _default_recognizer(str(path))


def _clean_added_ink(mask: np.ndarray) -> np.ndarray:
    """Drop long printed rules and tiny specks from a binary added-ink mask."""
    height, width = mask.shape
    binary = (mask > 0).astype(np.uint8) * 255
    if width >= 16:
        horizontal = cv2.morphologyEx(
            binary,
            cv2.MORPH_OPEN,
            np.ones((1, max(16, width // 4)), np.uint8),
        )
        binary = cv2.subtract(binary, horizontal)
    if height >= 12:
        vertical = cv2.morphologyEx(
            binary,
            cv2.MORPH_OPEN,
            np.ones((max(10, height // 2), 1), np.uint8),
        )
        binary = cv2.subtract(binary, vertical)
    if height > 2 and width > 2:
        binary[:1, :] = 0
        binary[-1:, :] = 0
        binary[:, :1] = 0
        binary[:, -1:] = 0
    count, labels, stats, _ = cv2.connectedComponentsWithStats(binary, 8)
    cleaned = np.zeros_like(binary)
    for index in range(1, count):
        if int(stats[index, cv2.CC_STAT_AREA]) >= 6:
            cleaned[labels == index] = 255
    return cleaned


def added_ink_mask(
    roi: np.ndarray, reference: np.ndarray | None = None
) -> np.ndarray:
    """Isolate user handwriting from printed form rules using the blank reference."""
    gray = np.asarray(roi, dtype=np.uint8)
    if reference is not None and reference.shape == gray.shape:
        blank = np.asarray(reference, dtype=np.uint8)
        # Camera photos are dimmer and lower-contrast than the blank template scan;
        # match the ROI background to the reference background before differencing so
        # a global exposure difference does not mark the whole page as added ink.
        roi_bg = max(float(np.percentile(gray, 90)), 1.0)
        ref_bg = max(float(np.percentile(blank, 90)), 1.0)
        adjusted = np.clip(
            gray.astype(np.float32) * (ref_bg / roi_bg), 0.0, 255.0
        )
        difference = np.abs(adjusted - blank.astype(np.float32))
        mask = (difference >= DIFF_THRESHOLD).astype(np.uint8) * 255
    else:
        mask = extract_ink_mask(gray).mask
    return _clean_added_ink(mask)


def prepare_line_image(
    roi: np.ndarray, reference: np.ndarray | None = None
) -> tuple[np.ndarray | None, int]:
    """Inference-consistent cleaned line strip and added-ink pixel count.

    Shared with offline training (`training/prepare_recognition_dataset.py`) so the
    recognizer sees the same preprocessing during training and at runtime.
    """
    mask = added_ink_mask(roi, reference)
    ink_pixels = int((mask > 0).sum())
    if ink_pixels < MIN_INK_PIXELS or ink_pixels / max(1, roi.size) < MIN_INK_RATIO:
        return None, ink_pixels
    columns = np.where((mask > 0).any(axis=0))[0]
    if columns.size == 0:
        return None, ink_pixels
    left = int(columns.min())
    right = int(columns.max()) + 1
    background = int(np.percentile(roi, 90))
    cleaned = np.full_like(roi, background)
    cleaned[mask > 0] = roi[mask > 0]
    return cleaned[:, left:right], ink_pixels


def read_handwriting_field(
    canonical: np.ndarray,
    field: FieldDef,
    recognizer: LineRecognizer,
    *,
    reference: np.ndarray | None = None,
) -> HandwritingReading | None:
    if field.box is None:
        return None
    x0 = max(0, min(canonical.shape[1], field.box.x))
    y0 = max(0, min(canonical.shape[0], field.box.y))
    x1 = max(x0, min(canonical.shape[1], field.box.x2))
    y1 = max(y0, min(canonical.shape[0], field.box.y2))
    roi = canonical[y0:y1, x0:x1]
    if roi.size == 0:
        return None
    reference_roi: np.ndarray | None = None
    if (
        reference is not None
        and reference.shape == canonical.shape
        and reference[y0:y1, x0:x1].shape == roi.shape
    ):
        reference_roi = reference[y0:y1, x0:x1]
    strip, ink_pixels = prepare_line_image(roi, reference_roi)
    if strip is None:
        return None
    reading = recognizer.recognize_line(strip)
    if not reading.text:
        return None
    return HandwritingReading(
        text=reading.text,
        confidence=reading.confidence,
        windows=reading.windows,
        ink_pixels=ink_pixels,
    )


def crop_box(gray: np.ndarray, box: Box) -> np.ndarray:
    height, width = gray.shape
    x0 = max(0, min(width, box.x))
    y0 = max(0, min(height, box.y))
    x1 = max(x0, min(width, box.x2))
    y1 = max(y0, min(height, box.y2))
    return gray[y0:y1, x0:x1]


__all__ = [
    "DIFF_THRESHOLD",
    "HANDWRITING_FIELDS",
    "MIN_SUGGESTION_CONFIDENCE",
    "WINDOW_HEIGHT",
    "WINDOW_PIXELS",
    "WINDOW_STRIDE",
    "WINDOW_WIDTH",
    "HandwritingError",
    "HandwritingReading",
    "HandwritingRecognizer",
    "LineRecognizer",
    "active_recognizer",
    "added_ink_mask",
    "crop_box",
    "decode_windows",
    "line_to_features",
    "line_windows",
    "prepare_line_image",
    "read_handwriting_field",
]
