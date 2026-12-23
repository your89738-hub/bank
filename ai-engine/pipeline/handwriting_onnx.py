"""ONNX CTC handwriting line recognizer (runtime side of the Colab training, D51).

`train_ctc_recognizer.py` exports a CNN+BiLSTM+CTC model to ONNX. This module runs that
artifact on CPU with `onnxruntime`, using the vocabulary sidecar written next to the
model. It is selected automatically when the active handwriting model in
`models/registry.json` is an `.onnx` file with a `vocabulary_file`.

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
DEFAULT_MAX_WIDTH = 512
DEFAULT_VERSION = "handwriting-onnx-v1"
INK_THRESHOLD = 0.35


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

    def validate(self) -> OnnxVocabulary:
        if not self.version.strip():
            raise OnnxHandwritingError("vocabulary version is required")
        if not self.vocabulary or len(self.vocabulary) < 2:
            raise OnnxHandwritingError("vocabulary needs a blank and at least one character")
        if self.vocabulary[0] != "":
            raise OnnxHandwritingError("vocabulary index 0 must be the CTC blank")
        if any(not isinstance(item, str) for item in self.vocabulary):
            raise OnnxHandwritingError("vocabulary entries must be strings")
        if len(set(self.vocabulary)) != len(self.vocabulary):
            raise OnnxHandwritingError("vocabulary contains duplicates")
        if self.height != HEIGHT:
            raise OnnxHandwritingError(f"vocabulary height must be {HEIGHT}")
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
            ).validate()
        except (TypeError, ValueError) as exc:
            raise OnnxHandwritingError("vocabulary JSON values are invalid") from exc


def save_vocabulary(
    path: str | Path,
    vocabulary: list[str],
    *,
    version: str = DEFAULT_VERSION,
    max_width: int = DEFAULT_MAX_WIDTH,
) -> None:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "version": version,
        "vocabulary": vocabulary,
        "height": HEIGHT,
        "max_width": max_width,
    }
    target.write_text(
        json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )


def _softmax(logits: np.ndarray) -> np.ndarray:
    shifted = logits - logits.max(axis=1, keepdims=True)
    exp = np.exp(shifted)
    return exp / exp.sum(axis=1, keepdims=True)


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
                max_width=max_width or DEFAULT_MAX_WIDTH,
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

    def recognize_line(self, gray: np.ndarray) -> HandwritingReading:
        features = line_to_features(gray)
        if features.shape[1] > self._vocabulary.max_width:
            features = cv2.resize(
                features,
                (self._vocabulary.max_width, HEIGHT),
                interpolation=cv2.INTER_AREA,
            )
        ink = features > INK_THRESHOLD
        ink_pixels = int(ink.sum())
        if ink_pixels < MIN_INK_PIXELS or ink_pixels / max(1, features.size) < MIN_INK_RATIO:
            return HandwritingReading(
                text="", confidence=0.0, windows=0, ink_pixels=ink_pixels
            )
        tensor = np.asarray(features, dtype=np.float32)[None, None, :, :]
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
        probabilities = _softmax(logits[0])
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
    "OnnxHandwritingError",
    "OnnxHandwritingRecognizer",
    "OnnxSession",
    "OnnxVocabulary",
    "save_vocabulary",
]
