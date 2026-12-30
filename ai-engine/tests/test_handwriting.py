from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from pipeline.handwriting import (
    HANDWRITING_FIELDS,
    WINDOW_HEIGHT,
    WINDOW_PIXELS,
    HandwritingError,
    HandwritingRecognizer,
    active_recognizer,
    added_ink_mask,
    decode_windows,
    line_to_features,
    line_windows,
    prepare_line_image,
    read_handwriting_field,
)
from pipeline.template import load_template
from tools.train_handwriting_model import discover_fonts, render_line

MODELS = Path(__file__).resolve().parent.parent / "models"
MYANMAR_MODEL = MODELS / "handwriting_line_v1.npz"


def test_constants_and_line_window_geometry() -> None:
    assert len(HANDWRITING_FIELDS) == 15
    assert "full_name" in HANDWRITING_FIELDS
    assert "nrc_number" not in HANDWRITING_FIELDS
    strip = np.zeros((WINDOW_HEIGHT, 16), dtype=np.float32)
    strip[:, 4:10] = 0.8
    windows = line_windows(strip)
    assert windows.shape == (1, WINDOW_PIXELS)
    double = np.zeros((WINDOW_HEIGHT, 32), dtype=np.float32)
    assert line_windows(double).shape == (3, WINDOW_PIXELS)
    small = line_to_features(np.full((16, 8), 255, dtype=np.uint8))
    assert small.shape == (WINDOW_HEIGHT, 16)


def test_decode_collapses_repeats_and_removes_blank() -> None:
    vocabulary = ["", "?", "?"]
    probabilities = np.zeros((5, 3), dtype=np.float32)
    for row, index in enumerate((1, 1, 0, 2, 2)):
        probabilities[row, index] = 0.9
    text, confidence = decode_windows(probabilities, vocabulary)
    assert text == "??"
    assert 0.85 <= confidence <= 0.95
    blank = np.zeros((2, 3), dtype=np.float32)
    blank[:, 0] = 1.0
    assert decode_windows(blank, vocabulary) == ("", 0.0)


def test_active_recognizer_is_the_english_onnx_model() -> None:
    recognizer = active_recognizer()
    assert recognizer.version == "paddleocr-en-rec-v1"
    assert len(recognizer.vocabulary) == 838
    assert recognizer.vocabulary[0] == ""
    blank = recognizer.recognize_line(np.full((WINDOW_HEIGHT, 64), 250, dtype=np.uint8))
    assert blank.text == "" and blank.confidence == 0.0


def test_myanmar_recognizer_loads_and_rejects_bad_artifacts(tmp_path: Path) -> None:
    recognizer = HandwritingRecognizer(MYANMAR_MODEL)
    assert recognizer.version == "handwriting-line-v1"
    assert recognizer.w1.shape[0] == WINDOW_PIXELS
    assert recognizer.w2.shape[1] == len(recognizer.vocabulary)
    probabilities = recognizer.predict_proba(np.zeros((2, WINDOW_PIXELS), dtype=np.float32))
    assert probabilities.shape == (2, len(recognizer.vocabulary))
    assert np.allclose(probabilities.sum(axis=1), 1.0, atol=1e-5)
    with pytest.raises(HandwritingError):
        HandwritingRecognizer(tmp_path / "missing.npz")
    bad = tmp_path / "bad.npz"
    np.savez_compressed(
        bad,
        W1=np.zeros((10, 10), dtype=np.float32),
        b1=np.zeros(10, dtype=np.float32),
        W2=np.zeros((10, 10), dtype=np.float32),
        b2=np.zeros(10, dtype=np.float32),
        vocab=np.asarray(["", "?"]),
    )
    with pytest.raises(HandwritingError):
        HandwritingRecognizer(bad)
    blank = recognizer.recognize_line(np.full((WINDOW_HEIGHT, 64), 250, dtype=np.uint8))
    assert blank.text == "" and blank.confidence == 0.0


def test_synthetic_line_decodes_and_added_ink_filters_reference() -> None:
    fonts = discover_fonts()
    if not fonts:
        pytest.skip("no Myanmar system font available")
    font = next((path for path in fonts if path.name == "mmrtext.ttf"), fonts[0])
    text = "???"
    gray = render_line(text, font, seed=1)
    reading = HandwritingRecognizer(MYANMAR_MODEL).recognize_line(gray)
    assert reading.text == text, reading
    assert reading.confidence > 0.5
    assert reading.windows == 5
    reference = np.full((32, 200), 250, dtype=np.uint8)
    mask = added_ink_mask(gray, reference[:, : gray.shape[1]])
    assert (mask > 0).sum() > 10
    assert (added_ink_mask(np.full((32, 200), 250, dtype=np.uint8)) > 0).sum() == 0


def test_read_handwriting_field_requires_added_ink() -> None:
    template = load_template()
    recognizer = HandwritingRecognizer(MYANMAR_MODEL)
    reference = np.asarray(Image.open(template.reference_image).convert("L"), dtype=np.uint8)
    field = template.field("full_name")
    assert read_handwriting_field(reference, field, recognizer, reference=reference) is None
    fonts = discover_fonts()
    if not fonts:
        pytest.skip("no Myanmar system font available")
    font = next((path for path in fonts if path.name == "mmrtext.ttf"), fonts[0])
    modified = reference.copy()
    line = render_line("???", font, height=field.box.height, seed=1)
    modified[field.box.y : field.box.y2, field.box.x : field.box.x + line.shape[1]] = line
    reading = read_handwriting_field(modified, field, recognizer, reference=reference)
    assert reading is not None
    assert reading.text == "???"
    assert reading.confidence > 0.5


def test_added_ink_mask_matches_camera_exposure_to_blank_reference() -> None:
    reference = np.full((32, 200), 250, dtype=np.uint8)
    reference[2:4, :] = 80  # printed rule in the blank template
    camera = np.clip(reference.astype(np.float32) * 0.65, 0, 255).astype(np.uint8)
    camera[10:24, 60:90] = 20  # dark handwriting stroke in the dim photo
    mask = added_ink_mask(camera, reference)
    assert (mask[10:24, 60:90] > 0).mean() > 0.8
    assert (mask[0:8, :] > 0).mean() < 0.1
    strip, ink_pixels = prepare_line_image(camera, reference)
    assert strip is not None
    assert ink_pixels > 50
    assert int((strip < 100).sum()) > 50
