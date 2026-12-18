from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest
from PIL import Image, ImageDraw

from pipeline.digits import (
    DigitClassifier,
    ModelError,
    read_digit_cell,
    read_digit_field,
)
from pipeline.segmentation import extract_ink_mask
from pipeline.template import PROVISIONAL_TEMPLATE_PATH, Box, load_template
from tools.synthetic_form import (
    _load_font,
    _paste_glyph,
    render_blank,
    render_form,
)

TEMPLATE = load_template(PROVISIONAL_TEMPLATE_PATH)


@pytest.fixture(scope="module")
def classifier() -> DigitClassifier:
    return DigitClassifier()


def _cell_image(character: str, *, angle: float = 0.0) -> np.ndarray:
    image = Image.new("L", (60, 80), 252)
    font = _load_font(["arial.ttf", "DejaVuSans.ttf"], 50)
    _paste_glyph(
        image,
        Box(5, 6, 50, 68),
        character,
        font,
        angle=angle,
        ink=30,
        offset=(0, 0),
    )
    return np.asarray(image, dtype=np.uint8)[6:74, 5:55]


def test_classifier_loads_model_metadata(classifier: DigitClassifier) -> None:
    assert classifier.version.startswith("digit-mlp")
    assert classifier.w1.shape[0] == 784
    assert classifier.w2.shape[1] == 10
    probabilities = classifier.predict_proba(np.zeros(784, dtype=np.float32))
    assert probabilities.shape == (1, 10)
    assert abs(float(probabilities.sum()) - 1.0) < 1e-5


def test_classifier_rejects_missing_or_bad_model(tmp_path: Path) -> None:
    with pytest.raises(ModelError):
        DigitClassifier(tmp_path / "missing.npz")
    bad = tmp_path / "bad.npz"
    np.savez_compressed(
        bad,
        W1=np.zeros((10, 10), dtype=np.float32),
        b1=np.zeros(10, dtype=np.float32),
        W2=np.zeros((10, 10), dtype=np.float32),
        b2=np.zeros(10, dtype=np.float32),
    )
    with pytest.raises(ModelError):
        DigitClassifier(bad)


def test_read_digit_cell_recognises_all_digits(classifier: DigitClassifier) -> None:
    for digit in "0123456789":
        reading = read_digit_cell(_cell_image(digit), classifier)
        assert reading.empty is False
        assert reading.digit == int(digit), (digit, reading)
        assert reading.confidence > 0.5
        assert reading.ink_ratio > 0.01


def test_blank_and_noisy_cells_are_empty(classifier: DigitClassifier) -> None:
    blank = np.full((68, 50), 252, dtype=np.uint8)
    reading = read_digit_cell(blank, classifier)
    assert reading.empty is True
    assert reading.digit is None
    assert reading.confidence == 0.0

    noisy = blank.copy()
    noisy[10:12, 10:12] = 20
    noisy[40, 30] = 30
    reading = read_digit_cell(noisy, classifier)
    assert reading.empty is True
    assert reading.digit is None


def test_grid_border_is_ignored_and_digit_kept(classifier: DigitClassifier) -> None:
    cell = np.full((68, 50), 252, dtype=np.uint8)
    image = Image.fromarray(cell, mode="L")
    draw = ImageDraw.Draw(image)
    draw.rectangle([0, 0, 49, 67], outline=40, width=2)
    font = _load_font(["arial.ttf", "DejaVuSans.ttf"], 48)
    _paste_glyph(image, Box(1, 1, 48, 66), "5", font, angle=0.0, ink=25, offset=(0, 0))
    reading = read_digit_cell(np.asarray(image, dtype=np.uint8), classifier)
    assert reading.empty is False
    assert reading.digit == 5
    assert reading.confidence > 0.5


def test_border_sliver_is_ignored_and_digit_kept(classifier: DigitClassifier) -> None:
    cell = _cell_image("0").copy()
    # A 1px-wide printed border fragment attached to the ROI edge used to merge
    # into the digit bbox and cause a misread (D46).
    cell[38:68, 0] = 30
    reading = read_digit_cell(cell, classifier)
    assert reading.empty is False
    assert reading.digit == 0, reading
    assert reading.confidence > 0.8, reading
    assert reading.bbox is not None and reading.bbox[0] > 0


def test_large_hollow_zero_is_not_discarded_as_frame() -> None:
    cell = np.full((68, 50), 252, dtype=np.uint8)
    image = Image.fromarray(cell, mode="L")
    draw = ImageDraw.Draw(image)
    draw.ellipse([4, 4, 45, 63], outline=25, width=4)
    ink = extract_ink_mask(np.asarray(image, dtype=np.uint8))
    assert ink.bbox is not None
    x0, y0, x1, y1 = ink.bbox
    assert (x1 - x0) >= 0.75 * 50
    assert (y1 - y0) >= 0.75 * 68


def test_digit_field_blank_and_partial_gap(classifier: DigitClassifier) -> None:
    blank = np.asarray(render_blank(), dtype=np.uint8)
    field = TEMPLATE.field("phone_number")
    reading = read_digit_field(blank, field, classifier)
    assert reading.has_ink is False
    assert reading.digits is None
    assert reading.confidence == 0.0
    assert reading.gap is False

    image = render_blank()
    font = _load_font(["arial.ttf", "DejaVuSans.ttf"], 46)
    for index, digit in ((0, "0"), (1, "9"), (3, "1")):
        _paste_glyph(
            image,
            field.cells[index],
            digit,
            font,
            angle=0.0,
            ink=25,
            offset=(0, 0),
        )
    reading = read_digit_field(np.asarray(image, dtype=np.uint8), field, classifier)
    assert reading.has_ink is True
    assert reading.digits == "091"
    assert reading.gap is True
    assert [cell.digit for cell in reading.cells[:4]] == [0, 9, None, 1]


def test_digit_field_reads_rendered_phone(classifier: DigitClassifier) -> None:
    image = np.asarray(
        render_form({"phone_number": "09123456789"}, seed=2),
        dtype=np.uint8,
    )
    reading = read_digit_field(image, TEMPLATE.field("phone_number"), classifier)
    assert reading.has_ink is True
    assert reading.digits == "09123456789"
    assert reading.gap is False
    assert reading.confidence > 0.5
