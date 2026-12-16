from __future__ import annotations

import io
import json
from pathlib import Path

from PIL import Image, ImageDraw

from pipeline.digits import DigitClassifier
from pipeline.extract import ENGINE_VERSION, FIELD_ORDER, extract_form
from pipeline.template import load_template
from tools.synthetic_form import render_blank, render_scan

TEMPLATE = load_template()

SAMPLE_VALUES = {
    "nrc_township": "12",
    "nrc_serial": "123456",
    "date_of_birth": "1990-04-12",
    "phone_number": "09123456789",
    "account_type": "Savings",
    "initial_deposit": 50000,
}


def _encode(image: Image.Image, fmt: str = "PNG", **save_kwargs) -> bytes:
    buffer = io.BytesIO()
    image.save(buffer, format=fmt, **save_kwargs)
    return buffer.getvalue()


def _assert_sample_fields(result) -> None:
    assert result.fields["full_name"] is None
    assert result.fields["address"] is None
    assert result.fields["branch"] is None
    assert result.fields["nrc_number"] is None
    assert result.fields["date_of_birth"] == "1990-04-12"
    assert result.fields["phone_number"] == "09123456789"
    assert result.fields["account_type"] == "Savings"
    assert result.fields["initial_deposit"] == 50000
    assert result.nrc_digits == {"township": "12", "serial": "123456"}
    for name in ("full_name", "address", "branch"):
        assert result.confidence[name] is None
    for name in (
        "nrc_number",
        "date_of_birth",
        "phone_number",
        "account_type",
        "initial_deposit",
    ):
        value = result.confidence[name]
        assert value is not None and 0.0 <= value <= 1.0
        assert value > 0.5, (name, value)
    assert set(result.fields) == set(FIELD_ORDER)
    assert set(result.confidence) == set(FIELD_ORDER)
    assert result.warnings == []


def test_extract_complete_form_from_bytes() -> None:
    data = render_scan(SAMPLE_VALUES, seed=1)
    result = extract_form(data)
    _assert_sample_fields(result)
    assert result.template_version == "v1-provisional"
    assert result.engine_version == ENGINE_VERSION
    assert result.image["page"]["method"] == "quad"
    assert result.image["canonical_size"] == [1000, 1414]
    assert result.image["original_size"] == [1096, 1510]
    assert set(result.field_boxes) == set(TEMPLATE.fields)
    assert result.evidence["date_of_birth"]["raw_digits"] == "12041990"
    assert len(result.evidence["phone_number"]["cells"]) == 11
    assert result.timings_ms["total"] >= result.timings_ms["preprocess"] >= 0
    payload = result.to_dict()
    json.dumps(payload)
    assert payload["fields"] == result.fields


def test_extract_multiple_seeds_current_account() -> None:
    values = dict(SAMPLE_VALUES)
    values["account_type"] = "Current"
    values["initial_deposit"] = 250000
    for seed in (2, 3, 4):
        result = extract_form(render_scan(values, seed=seed))
        assert result.fields["account_type"] == "Current"
        assert result.fields["initial_deposit"] == 250000
        assert result.fields["phone_number"] == "09123456789"
        assert result.fields["date_of_birth"] == "1990-04-12"
        assert result.nrc_digits == {"township": "12", "serial": "123456"}
        assert result.warnings == []


def test_extract_accepts_paths_and_common_image_formats(tmp_path: Path) -> None:
    scan = Image.open(io.BytesIO(render_scan(SAMPLE_VALUES, seed=5))).convert("L")
    for fmt, suffix, kwargs in (
        ("PNG", ".png", {}),
        ("JPEG", ".jpg", {"quality": 92}),
        ("TIFF", ".tif", {}),
        ("WEBP", ".webp", {"quality": 92}),
    ):
        path = tmp_path / f"form{suffix}"
        scan.save(path, format=fmt, **kwargs)
        result = extract_form(path)
        assert result.fields["date_of_birth"] == "1990-04-12", fmt
        assert result.fields["phone_number"] == "09123456789", fmt
        assert result.fields["initial_deposit"] == 50000, fmt
        assert result.fields["account_type"] == "Savings", fmt


def test_extract_robust_to_skew_noise_and_jpeg() -> None:
    data = render_scan(
        SAMPLE_VALUES,
        seed=7,
        rotate_deg=3.0,
        jitter=4.0,
        noise=3.0,
        blur=0.4,
        jpeg_quality=90,
        margin=70,
    )
    result = extract_form(data)
    _assert_sample_fields(result)
    assert result.image["page"]["method"] == "quad"


def test_extract_blank_form_has_no_machine_values() -> None:
    result = extract_form(render_scan({}, seed=8))
    for name in (
        "full_name",
        "nrc_number",
        "date_of_birth",
        "phone_number",
        "address",
        "branch",
        "account_type",
        "initial_deposit",
    ):
        assert result.fields[name] is None
        assert result.confidence[name] is None
    assert result.nrc_digits == {"township": None, "serial": None}
    assert result.warnings == []


def test_extract_invalid_date_is_rejected_with_raw_digits() -> None:
    result = extract_form(render_scan({"date_of_birth": "31-02-2000"}, seed=9))
    assert result.fields["date_of_birth"] is None
    assert result.confidence["date_of_birth"] is None
    assert "date_of_birth_invalid" in result.warnings
    assert result.evidence["date_of_birth"]["raw_digits"] == "31022000"


def test_extract_incomplete_date_is_reported() -> None:
    result = extract_form(render_scan({"date_of_birth": "120419"}, seed=10))
    assert result.fields["date_of_birth"] is None
    assert result.confidence["date_of_birth"] is None
    assert "date_of_birth_incomplete" in result.warnings


def test_extract_nrc_digit_group_reflects_missing_digits() -> None:
    result = extract_form(render_scan({"nrc_township": "12", "nrc_serial": "123"}, seed=11))
    assert result.nrc_digits == {"township": "12", "serial": "123"}
    assert "digit_count_below_minimum:nrc_serial" in result.warnings
    assert result.confidence["nrc_number"] is not None


def test_extract_short_phone_is_returned_with_warning() -> None:
    result = extract_form(render_scan({"phone_number": "0912345"}, seed=12))
    assert result.fields["phone_number"] == "0912345"
    assert "digit_count_out_of_range:phone_number" in result.warnings


def test_extract_ambiguous_account_type_warns() -> None:
    image = render_blank()
    draw = ImageDraw.Draw(image)
    account_field = TEMPLATE.field("account_type")
    for _, box in account_field.options:
        draw.line(
            [(box.x + 8, box.y + 22), (box.x + 17, box.y + 31), (box.x + 34, box.y + 9)],
            fill=20,
            width=4,
        )
    result = extract_form(_encode(image))
    assert result.fields["account_type"] in {"Savings", "Current"}
    assert "account_type_ambiguous" in result.warnings
    assert result.confidence["account_type"] is not None
    assert result.confidence["account_type"] <= 0.35


def test_extract_custom_classifier_is_used() -> None:
    classifier = DigitClassifier()
    result = extract_form(render_scan(SAMPLE_VALUES, seed=13), classifier=classifier)
    assert result.fields["date_of_birth"] == "1990-04-12"
