from __future__ import annotations

import importlib.util
import json
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from pipeline.handwriting import HandwritingError, active_recognizer
from pipeline.handwriting_onnx import (
    OnnxHandwritingError,
    OnnxHandwritingRecognizer,
    OnnxVocabulary,
    save_vocabulary,
)

VOCABULARY = ["", "A", "u", "n", "g", " "]


class FakeSession:
    def __init__(self, logits: np.ndarray) -> None:
        self.logits = np.asarray(logits, dtype=np.float32)
        self.feed: dict | None = None

    def get_inputs(self):
        return [SimpleNamespace(name="image")]

    def run(self, output_names, input_feed):
        del output_names
        self.feed = input_feed
        return [self.logits]


def _line(width: int = 64) -> np.ndarray:
    image = np.full((32, width), 250, dtype=np.uint8)
    image[6:28, 8:24] = 20
    return image


def _one_hot(sequence: list[int], classes: int = len(VOCABULARY)) -> np.ndarray:
    logits = np.full((1, len(sequence), classes), -8.0, dtype=np.float32)
    for row, index in enumerate(sequence):
        logits[0, row, index] = 8.0
    return logits


def test_onnx_recognizer_decodes_greedy_ctc_from_a_fake_session() -> None:
    session = FakeSession(_one_hot([1, 1, 0, 2, 4]))
    recognizer = OnnxHandwritingRecognizer(
        session=session, vocabulary=VOCABULARY, version="english-line-v1"
    )

    reading = recognizer.recognize_line(_line())

    assert recognizer.version == "english-line-v1"
    assert recognizer.vocabulary == VOCABULARY
    assert reading.text == "Aug"
    assert reading.windows == 5
    assert reading.ink_pixels > 0
    assert session.feed is not None
    tensor = session.feed["image"]
    assert tensor.shape == (1, 1, 32, 64)
    # Ink-positive features: background is near zero, the stroke is high.
    assert tensor[0, 0, 0, 0] < 0.2
    assert tensor[0, 0, 16, 12] > 0.5


def test_blank_line_does_not_call_the_model() -> None:
    session = FakeSession(_one_hot([1]))
    recognizer = OnnxHandwritingRecognizer(session=session, vocabulary=VOCABULARY)

    reading = recognizer.recognize_line(np.full((32, 64), 250, dtype=np.uint8))

    assert reading.text == ""
    assert reading.confidence == 0.0
    assert session.feed is None


def test_wide_lines_are_capped_to_max_width() -> None:
    session = FakeSession(_one_hot([1]))
    recognizer = OnnxHandwritingRecognizer(
        session=session, vocabulary=VOCABULARY, max_width=32
    )

    recognizer.recognize_line(_line(200))

    assert session.feed is not None
    assert session.feed["image"].shape == (1, 1, 32, 32)


def test_vocabulary_and_output_shape_are_validated() -> None:
    for vocabulary in (["A"], ["", "A", "A"], ["A", ""]):
        with pytest.raises(OnnxHandwritingError):
            OnnxHandwritingRecognizer(session=FakeSession(_one_hot([1])), vocabulary=vocabulary)
    bad = OnnxHandwritingRecognizer(session=FakeSession(np.zeros((1, 4, 7))), vocabulary=VOCABULARY)
    with pytest.raises(OnnxHandwritingError, match="unexpected shape"):
        bad.recognize_line(_line())
    empty = OnnxHandwritingRecognizer(
        session=SimpleNamespace(get_inputs=list, run=lambda *a: []),
        vocabulary=VOCABULARY,
        input_name="image",
    )
    with pytest.raises(OnnxHandwritingError, match="no outputs"):
        empty.recognize_line(_line())


def test_vocabulary_json_round_trip_and_errors(tmp_path: Path) -> None:
    path = tmp_path / "vocab.json"
    save_vocabulary(path, VOCABULARY, version="english-line-v1", max_width=256)
    vocabulary = OnnxVocabulary.load(path)
    assert vocabulary.version == "english-line-v1"
    assert vocabulary.vocabulary == VOCABULARY
    assert vocabulary.max_width == 256
    with pytest.raises(OnnxHandwritingError):
        OnnxVocabulary.load(tmp_path / "missing.json")
    bad = tmp_path / "bad.json"
    bad.write_text("not json", encoding="utf-8")
    with pytest.raises(OnnxHandwritingError):
        OnnxVocabulary.load(bad)
    bad.write_text(json.dumps({"version": "x"}), encoding="utf-8")
    with pytest.raises(OnnxHandwritingError):
        OnnxVocabulary.load(bad)


def test_missing_model_and_onnxruntime_errors(tmp_path: Path) -> None:
    with pytest.raises(OnnxHandwritingError, match="not found"):
        OnnxHandwritingRecognizer(tmp_path / "missing.onnx")
    if importlib.util.find_spec("onnxruntime") is None:
        model = tmp_path / "model.onnx"
        model.write_bytes(b"not-a-real-model")
        with pytest.raises(OnnxHandwritingError, match="onnxruntime"):
            OnnxHandwritingRecognizer(model)


def test_active_recognizer_rejects_onnx_without_vocabulary(tmp_path: Path, monkeypatch) -> None:
    from pipeline.model_registry import sha256_file

    model = tmp_path / "line.onnx"
    model.write_bytes(b"onnx-bytes")
    registry = {
        "schema_version": 1,
        "models": {
            "english_line": {
                "kind": "handwriting",
                "file": "line.onnx",
                "version": "english-line-v1",
                "sha256": sha256_file(model),
                "status": "active",
            }
        },
        "active": {"handwriting": "english_line"},
        "history": [],
    }
    path = tmp_path / "registry.json"
    path.write_text(json.dumps(registry), encoding="utf-8")
    monkeypatch.setenv("OPENFLOW_MODEL_REGISTRY", str(path))

    with pytest.raises(HandwritingError, match="vocabulary_file"):
        active_recognizer()


def _probability_rows(sequence: list[int], peak: float = 0.8) -> np.ndarray:
    classes = len(VOCABULARY)
    rest = (1.0 - peak) / (classes - 1)
    matrix = np.full((1, len(sequence), classes), rest, dtype=np.float32)
    for row, index in enumerate(sequence):
        matrix[0, row, index] = peak
    return matrix


def test_paddleocr_profile_preprocesses_three_channel_48px_and_decodes_probabilities() -> None:
    session = FakeSession(_probability_rows([1, 1, 0, 2, 4]))
    recognizer = OnnxHandwritingRecognizer(
        session=session,
        vocabulary=VOCABULARY,
        version="paddleocr-en-rec-v1",
        height=48,
        channels=3,
        preprocess="paddleocr",
        output="probabilities",
    )

    reading = recognizer.recognize_line(_line(64))

    assert reading.text == "Aug"
    assert session.feed is not None
    tensor = session.feed["image"]
    assert tensor.dtype == np.float32
    assert tensor.shape == (1, 3, 48, 96)
    np.testing.assert_allclose(tensor[0, 0], tensor[0, 1], atol=1e-6)
    # PaddleOCR normalisation keeps light background positive and dark ink negative.
    assert tensor[0, 0, 0, 0] > 0.9
    assert tensor[0, 0, 24, 24] < -0.5


def test_paddleocr_auto_output_detects_softmax_and_caps_width() -> None:
    session = FakeSession(_probability_rows([1]))
    recognizer = OnnxHandwritingRecognizer(
        session=session,
        vocabulary=VOCABULARY,
        height=48,
        channels=3,
        preprocess="paddleocr",
        output="auto",
        max_width=64,
    )

    reading = recognizer.recognize_line(_line(200))

    assert reading.text == "A"
    assert session.feed is not None
    assert session.feed["image"].shape == (1, 3, 48, 64)


def test_paddleocr_blank_line_does_not_call_model() -> None:
    session = FakeSession(_probability_rows([1]))
    recognizer = OnnxHandwritingRecognizer(
        session=session,
        vocabulary=VOCABULARY,
        height=48,
        channels=3,
        preprocess="paddleocr",
        output="auto",
    )

    reading = recognizer.recognize_line(np.full((32, 64), 250, dtype=np.uint8))

    assert reading.text == ""
    assert session.feed is None


def test_paddleocr_vocabulary_round_trip_and_validation(tmp_path: Path) -> None:
    path = tmp_path / "paddle.vocab.json"
    save_vocabulary(
        path,
        VOCABULARY,
        version="paddleocr-en-rec-v1",
        height=48,
        max_width=640,
        channels=3,
        preprocess="paddleocr",
        output="auto",
    )
    loaded = OnnxVocabulary.load(path)
    assert loaded.version == "paddleocr-en-rec-v1"
    assert loaded.height == 48
    assert loaded.channels == 3
    assert loaded.preprocess == "paddleocr"
    assert loaded.output == "auto"
    assert loaded.max_width == 640
    with pytest.raises(OnnxHandwritingError):
        save_vocabulary(path, VOCABULARY, height=48)
    with pytest.raises(OnnxHandwritingError):
        save_vocabulary(
            path,
            VOCABULARY,
            height=48,
            channels=1,
            preprocess="paddleocr",
        )
    with pytest.raises(OnnxHandwritingError):
        save_vocabulary(
            path,
            VOCABULARY,
            height=48,
            channels=3,
            preprocess="paddleocr",
            output="bad",
        )


def test_paddleocr_profile_allows_duplicate_official_dict_entries(tmp_path: Path) -> None:
    vocabulary = ["", "A", "a", "A", " "]
    rows = np.zeros((1, 3, len(vocabulary)), dtype=np.float32)
    for row, index in enumerate([1, 3, 4]):
        rows[0, row, 0] = 0.2
        rows[0, row, index] = 0.8
    path = tmp_path / "paddle.vocab.json"
    save_vocabulary(
        path,
        vocabulary,
        version="paddleocr-en-rec-v1",
        height=48,
        channels=3,
        preprocess="paddleocr",
        output="auto",
    )
    loaded = OnnxVocabulary.load(path)
    assert loaded.vocabulary == vocabulary
    recognizer = OnnxHandwritingRecognizer(
        session=FakeSession(rows), vocabulary_path=path
    )
    reading = recognizer.recognize_line(_line())
    assert reading.text == "AA "
    with pytest.raises(OnnxHandwritingError):
        save_vocabulary(tmp_path / "dup.json", ["", "A", "A"])
