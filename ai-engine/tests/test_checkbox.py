from __future__ import annotations

import numpy as np
from PIL import ImageDraw

from pipeline.checkbox import read_checkbox_group
from pipeline.template import PROVISIONAL_TEMPLATE_PATH, load_template
from tools.synthetic_form import render_blank, render_form

TEMPLATE = load_template(PROVISIONAL_TEMPLATE_PATH)
ACCOUNT_FIELD = TEMPLATE.field("account_type")


def test_blank_checkboxes_have_no_value() -> None:
    image = np.asarray(render_blank(), dtype=np.uint8)
    reading = read_checkbox_group(image, ACCOUNT_FIELD)
    assert reading.value is None
    assert reading.confidence == 0.0
    assert reading.ambiguous is False
    assert all(option.marked is False for option in reading.options)


def test_rendered_checkbox_marks_are_recognised() -> None:
    for seed in range(10):
        for value in ("Savings", "Current"):
            image = np.asarray(render_form({"account_type": value}, seed=seed), dtype=np.uint8)
            reading = read_checkbox_group(image, ACCOUNT_FIELD)
            assert reading.value == value, (seed, value, reading)
            assert reading.ambiguous is False
            assert reading.confidence > 0.7
            marked = [option.value for option in reading.options if option.marked]
            assert marked == [value]


def test_inset_printed_checkbox_outline_is_ignored() -> None:
    for inset in (2, 3, 4):
        image = render_blank()
        draw = ImageDraw.Draw(image)
        for _, box in ACCOUNT_FIELD.options:
            draw.rectangle(
                [box.x + inset, box.y + inset, box.x2 - 1 - inset, box.y2 - 1 - inset],
                outline=60,
                width=2,
            )
        blank_reading = read_checkbox_group(np.asarray(image, dtype=np.uint8), ACCOUNT_FIELD)
        assert blank_reading.value is None, (inset, blank_reading)
        assert blank_reading.ambiguous is False
        assert all(not option.marked for option in blank_reading.options)

        box = dict(ACCOUNT_FIELD.options)["Savings"]
        draw.line(
            [
                (box.x + inset + 8, box.y + inset + 22),
                (box.x + inset + 17, box.y + inset + 31),
                (box.x + inset + 34, box.y + inset + 9),
            ],
            fill=25,
            width=4,
        )
        marked_reading = read_checkbox_group(np.asarray(image, dtype=np.uint8), ACCOUNT_FIELD)
        assert marked_reading.value == "Savings", (inset, marked_reading)
        assert marked_reading.ambiguous is False


def test_both_boxes_marked_is_ambiguous() -> None:
    image = render_blank()
    draw = ImageDraw.Draw(image)
    for value, box in ACCOUNT_FIELD.options:
        width = 5 if value == "Savings" else 3
        draw.line(
            [
                (box.x + 8, box.y + 22),
                (box.x + 17, box.y + 31),
                (box.x + 34, box.y + 9),
            ],
            fill=25,
            width=width,
        )
    reading = read_checkbox_group(np.asarray(image, dtype=np.uint8), ACCOUNT_FIELD)
    assert reading.ambiguous is True
    assert reading.value in {"Savings", "Current"}
    assert reading.confidence <= 0.35
    assert all(option.marked for option in reading.options)


def test_tiny_specks_do_not_mark_a_checkbox() -> None:
    image = render_blank()
    draw = ImageDraw.Draw(image)
    box = ACCOUNT_FIELD.options[0][1]
    draw.point((box.x + 10, box.y + 10), fill=20)
    draw.point((box.x + 11, box.y + 10), fill=20)
    reading = read_checkbox_group(np.asarray(image, dtype=np.uint8), ACCOUNT_FIELD)
    assert reading.value is None
    assert all(option.marked is False for option in reading.options)
