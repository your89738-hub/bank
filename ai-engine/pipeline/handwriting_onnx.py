"""ONNX CTC handwriting line recognizer (runtime side of the Colab training, D51).

`train_ctc_recognizer.py` exports a CNN+BiLSTM+CTC model to ONNX, and
`finetune_paddleocr.py` scaffolds PaddleOCR English fine-tuning/export. This module runs
either artifact on CPU with `onnxruntime`, using the vocabulary sidecar written next to
the model. It is selected automatically when the active handwriting model in
`models/registry.json` is an `.onnx` file with a `vocabulary_file`.

The sidecar defaults to the original ink-positive 32px single-channel profile; a
PaddleOCR export uses `preprocess: "paddleocr"` (48px, 3-channel, BGR, normalized).

`onnxruntime` is an optional dependency (see `requirements-onnx.txt`): the default
shipped model is the NumPy MLP and needs nothing extra. Tests inject a fake session so
they never require the package or a real model.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

import cv2
import numpy as np

from pipeline.handwriting import (
    MIN_INK_PIXELS,
    MIN_INK_RATIO,
    HandwritingReading,
    decode_windows,
    line_to_features,
)

HEIGHT = 32
PADDLE_HEIGHT = 48
DEFAULT_MAX_WIDTH = 512
DEFAULT_VERSION = "handwriting-onnx-v1"
INK_THRESHOLD = 0.35
PREPROCESS_PROFILES = ("ink", "paddleocr")
OUTPUT_MODES = ("logits", "probabilities", "auto")


class OnnxHandwritingError(ValueError):
    """The ONNX model, vocabulary or runtime output is missing or malformed."""


class OnnxSession(Protocol):
    def get_inputs(self) -> list[Any]: ...

    def run(self, output_names: Any, input_feed: dict[str, Any]) -> list[Any]: ...


@dataclass(frozen=True)
class OnnxVocabulary:
    version: str
    vocabulary: list[str]
    height: int = HEIGHT
    max_width: int = DEFAULT_MAX_WIDTH
    channels: int = 1
    preprocess: str = "ink"
    output: str = "logits"

    def validate(self) -> OnnxVocabulary:
        if not self.version.strip():
            raise OnnxHandwritingError("vocabulary version is required")
        if not self.vocabulary or len(self.vocabulary) < 2:
            raise OnnxHandwritingError("vocabulary needs a blank and at least one character")
        if self.vocabulary[0] != "":
            raise OnnxHandwritingError("vocabulary index 0 must be the CTC blank")
        if any(not isinstance(item, str) for item in self.vocabulary):
            raise OnnxHandwritingError("vocabulary entries must be strings")
        if (
            len(set(self.vocabulary)) != len(self.vocabulary)
            and self.preprocess != "paddleocr"
        ):
            raise OnnxHandwritingError("vocabulary contains duplicates")
        if self.preprocess not in PREPROCESS_PROFILES:
            raise OnnxHandwritingError(f"unsupported preprocess profile: {self.preprocess}")
        if self.output not in OUTPUT_MODES:
            raise OnnxHandwritingError(f"unsupported output mode: {self.output}")
        if self.preprocess == "ink":
            if self.height != HEIGHT:
                raise OnnxHandwritingError(f"vocabulary height must be {HEIGHT}")
            if self.channels != 1:
                raise OnnxHandwritingError("ink vocabulary channels must be 1")
        else:
            if self.height != PADDLE_HEIGHT:
                raise OnnxHandwritingError(
                    f"paddleocr vocabulary height must be {PADDLE_HEIGHT}"
                )
            if self.channels != 3:
                raise OnnxHandwritingError("paddleocr vocabulary channels must be 3")
        if self.max_width <= 0:
            raise OnnxHandwritingError("vocabulary max_width must be positive")
        return self

    @classmethod
    def load(cls, path: str | Path) -> OnnxVocabulary:
        source = Path(path)
        if not source.is_file():
            raise OnnxHandwritingError(f"vocabulary file not found: {source}")
        try:
            data = json.loads(source.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise OnnxHandwritingError(f"cannot read vocabulary {source}: {exc}") from exc
        if not isinstance(data, dict) or not isinstance(data.get("vocabulary"), list):
            raise OnnxHandwritingError("vocabulary JSON must contain a vocabulary list")
        try:
            return cls(
                version=str(data.get("version", DEFAULT_VERSION)),
                vocabulary=[str(item) for item in data["vocabulary"]],
                height=int(data.get("height", HEIGHT)),
                max_width=int(data.get("max_width", DEFAULT_MAX_WIDTH)),
                channels=int(data.get("channels", 1)),
                preprocess=str(data.get("preprocess", "ink")),
                output=str(data.get("output", "logits")),
            ).validate()
        except (TypeError, ValueError) as exc:
            raise OnnxHandwritingError("vocabulary JSON values are invalid") from exc


def save_vocabulary(
    path: str | Path,
    vocabulary: list[str],
    *,
    version: str = DEFAULT_VERSION,
    height: int = HEIGHT,
    max_width: int = DEFAULT_MAX_WIDTH,
    channels: int = 1,
    preprocess: str = "ink",
    output: str = "logits",
) -> None:
    profile = OnnxVocabulary(
        version=version,
        vocabulary=list(vocabulary),
        height=height,
        max_width=max_width,
        channels=channels,
        preprocess=preprocess,
        output=output,
    ).validate()
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "version": profile.version,
        "vocabulary": profile.vocabulary,
        "height": profile.height,
        "max_width": profile.max_width,
        "channels": profile.channels,
        "preprocess": profile.preprocess,
        "output": profile.output,
    }
    target.write_text(
        json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )


def _softmax(logits: np.ndarray) -> np.ndarray:
    shifted = logits - logits.max(axis=1, keepdims=True)
    exp = np.exp(shifted)
    return exp / exp.sum(axis=1, keepdims=True)


def _normalise_probabilities(values: np.ndarray) -> np.ndarray:
    clipped = np.clip(values, 0.0, None)
    totals = clipped.sum(axis=1, keepdims=True)
    if not np.all(totals > 0.0):
        raise OnnxHandwritingError("ONNX model returned an invalid probability row")
    return clipped / totals


def _to_probabilities(raw: np.ndarray, mode: str) -> np.ndarray:
    if mode == "logits":
        return _softmax(raw)
    if mode == "probabilities":
        return _normalise_probabilities(raw)
    if (
        raw.size > 0
        and np.all(np.isfinite(raw))
        and np.all(raw >= 0.0)
        and np.all(raw <= 1.0)
        and np.allclose(raw.sum(axis=1), 1.0, atol=0.05)
    ):
        return _normalise_probabilities(raw)
    return _softmax(raw)


class OnnxHandwritingRecognizer:
    """Run one ONNX CTC line model with the vocabulary sidecar from the registry."""

    def __init__(
        self,
        model_path: str | Path | None = None,
        vocabulary_path: str | Path | None = None,
        *,
        session: OnnxSession | None = None,
        vocabulary: list[str] | None = None,
        version: str | None = None,
        max_width: int | None = None,
        input_name: str | None = None,
        height: int = HEIGHT,
        channels: int = 1,
        preprocess: str = "ink",
        output: str = "logits",
    ) -> None:
        if session is None:
            if model_path is None:
                raise OnnxHandwritingError("an ONNX model path is required")
            source = Path(model_path)
            if not source.is_file():
                raise OnnxHandwritingError(f"ONNX model not found: {source}")
            try:
                import onnxruntime  # type: ignore[import-not-found]
            except ImportError as exc:
                raise OnnxHandwritingError(
                    "onnxruntime is not installed; install requirements-onnx.txt"
                ) from exc
            session = onnxruntime.InferenceSession(
                str(source), providers=["CPUExecutionProvider"]
            )
        self._session = session
        self._input_name = input_name or str(session.get_inputs()[0].name)

        if vocabulary is not None:
            self._vocabulary = OnnxVocabulary(
                version=version or DEFAULT_VERSION,
                vocabulary=list(vocabulary),
                height=height,
                max_width=max_width or DEFAULT_MAX_WIDTH,
                channels=channels,
                preprocess=preprocess,
                output=output,
            ).validate()
        else:
            if vocabulary_path is None:
                raise OnnxHandwritingError("a vocabulary file is required")
            self._vocabulary = OnnxVocabulary.load(vocabulary_path)

    @property
    def vocabulary(self) -> list[str]:
        return list(self._vocabulary.vocabulary)

    @property
    def version(self) -> str:
        return self._vocabulary.version

    def _build_tensor(self, gray: np.ndarray, features: np.ndarray) -> np.ndarray:
        profile = self._vocabulary
        if profile.preprocess == "paddleocr":
            array = np.asarray(gray, dtype=np.uint8)
            height, width = array.shape
            target_height = profile.height
            target_width = max(1, round(width * target_height / max(1, height)))
            target_width = min(target_width, profile.max_width)
            interpolation = cv2.INTER_AREA if target_height < height else cv2.INTER_LINEAR
            resized = cv2.resize(
                array, (target_width, target_height), interpolation=interpolation
            )
            # PaddleOCR recognizers take BGR 3-channel images normalised to [-1, 1].
            bgr = cv2.cvtColor(resized, cv2.COLOR_GRAY2BGR)
            normalised = (bgr.astype(np.float32) - 127.5) / 127.5
            return normalised.transpose(2, 0, 1)[None, ...].astype(np.float32)
        if features.shape[1] > profile.max_width:
            features = cv2.resize(
                features,
                (profile.max_width, profile.height),
                interpolation=cv2.INTER_AREA,
            )
        return np.asarray(features, dtype=np.float32)[None, None, :, :]

    def recognize_line(self, gray: np.ndarray) -> HandwritingReading:
        features = line_to_features(gray)
        ink = features > INK_THRESHOLD
        ink_pixels = int(ink.sum())
        if ink_pixels < MIN_INK_PIXELS or ink_pixels / max(1, features.size) < MIN_INK_RATIO:
            return HandwritingReading(
                text="", confidence=0.0, windows=0, ink_pixels=ink_pixels
            )
        tensor = self._build_tensor(gray, features)
        outputs = self._session.run(None, {self._input_name: tensor})
        if not outputs:
            raise OnnxHandwritingError("ONNX model returned no outputs")
        logits = np.asarray(outputs[0], dtype=np.float32)
        if (
            logits.ndim != 3
            or logits.shape[0] != 1
            or logits.shape[2] != len(self._vocabulary.vocabulary)
        ):
            raise OnnxHandwritingError("ONNX model output has an unexpected shape")
        probabilities = _to_probabilities(logits[0], self._vocabulary.output)
        text, confidence = decode_windows(probabilities, self._vocabulary.vocabulary)
        return HandwritingReading(
            text=text,
            confidence=round(confidence, 4),
            windows=int(probabilities.shape[0]),
            ink_pixels=ink_pixels,
        )


__all__ = [
    "DEFAULT_MAX_WIDTH",
    "DEFAULT_VERSION",
    "HEIGHT",
    "OUTPUT_MODES",
    "PADDLE_HEIGHT",
    "PREPROCESS_PROFILES",
    "OnnxHandwritingError",
    "OnnxHandwritingRecognizer",
    "OnnxSession",
    "OnnxVocabulary",
    "save_vocabulary",
]
