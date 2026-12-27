from __future__ import annotations

import io
import json
from dataclasses import replace
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

from pipeline.digits import DigitClassifier
from pipeline.extract import ENGINE_VERSION, FIELD_ORDER
from pipeline.extract import extract_form as engine_extract_form
from pipeline.handwriting import HandwritingReading
from pipeline.template import PROVISIONAL_TEMPLATE_PATH, load_template
from tools.synthetic_form import (
    _load_font,
    _paste_glyph,
    render_blank,
    render_form,
    render_photo,
    render_scan,
)

TEMPLATE = load_template(PROVISIONAL_TEMPLATE_PATH)


def extract_form(source, *, template=None, classifier=None):
    """Legacy extract tests exercise the explicit provisional layout (D48)."""
    return engine_extract_form(
        source,
        template=template or TEMPLATE,
        classifier=classifier,
    )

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


def test_extract_previously_failing_seeds_have_no_misreads() -> None:
    for seed in (34, 75, 233):
        result = extract_form(render_scan(SAMPLE_VALUES, seed=seed))
        _assert_sample_fields(result)


def test_extract_handles_shadow_and_vignette() -> None:
    raw = render_scan(SAMPLE_VALUES, seed=5)
    gray = np.asarray(Image.open(io.BytesIO(raw)).convert("L"), dtype=np.float32)
    shadow = np.clip(
        gray * np.linspace(0.55, 1.0, gray.shape[1], dtype=np.float32)[None, :], 0, 255
    ).astype(np.uint8)
    vignette = np.clip(
        gray
        * (
            0.45
            + 0.55
            * np.exp(
                -((np.arange(gray.shape[0]) / gray.shape[0] - 0.5) ** 2) / 0.08
            )
        ).astype(np.float32)[:, None],
        0,
        255,
    ).astype(np.uint8)
    for image in (shadow, vignette):
        result = extract_form(_encode(Image.fromarray(image, mode="L")))
        _assert_sample_fields(result)
        assert result.image["page"]["method"] == "quad"


def test_extract_ignores_outer_scanner_frame() -> None:
    scan = Image.open(io.BytesIO(render_scan(SAMPLE_VALUES, seed=5, margin=120))).convert("L")
    width, height = scan.size
    canvas = Image.new("L", (width + 160, height + 160), 245)
    canvas.paste(scan, (80, 80))
    draw = ImageDraw.Draw(canvas)
    draw.rectangle([15, 15, canvas.size[0] - 16, canvas.size[1] - 16], outline=40, width=5)
    result = extract_form(_encode(canvas))
    _assert_sample_fields(result)
    assert result.image["page"]["method"] == "quad"


def test_extract_corrects_all_four_orientations() -> None:
    upright = Image.open(io.BytesIO(render_scan(SAMPLE_VALUES, seed=21, margin=200))).convert("L")
    expected_shifts = {0: 0, 90: 3, 180: 2, 270: 1}
    for degrees, shift in expected_shifts.items():
        source = (
            upright
            if degrees == 0
            else upright.rotate(degrees, expand=True, fillcolor=246)
        )
        result = extract_form(_encode(source))
        _assert_sample_fields(result)
        assert result.image["page"]["orientation_shift"] == shift, degrees


def test_extract_suppresses_values_with_internal_digit_gaps() -> None:
    font = _load_font(["arial.ttf"], 44)

    image = render_form({}, seed=31)
    phone = TEMPLATE.field("phone_number")
    for index, character in zip((0, 1, 2, 4, 5, 6, 7, 8, 9, 10), "0912345678", strict=True):
        _paste_glyph(image, phone.cells[index], character, font, angle=0, ink=25, offset=(0, 0))
    result = extract_form(_encode(image))
    assert result.fields["phone_number"] is None
    assert result.confidence["phone_number"] is None
    assert "digit_gap:phone_number" in result.warnings
    assert result.evidence["phone_number"]["gap"] is True

    image = render_form({}, seed=31)
    deposit = TEMPLATE.field("initial_deposit")
    for index, character in zip((9, 8, 7, 5, 4, 3, 2, 1, 0), "987654321", strict=True):
        _paste_glyph(image, deposit.cells[index], character, font, angle=0, ink=25, offset=(0, 0))
    result = extract_form(_encode(image))
    assert result.fields["initial_deposit"] is None
    assert result.confidence["initial_deposit"] is None
    assert "digit_gap:initial_deposit" in result.warnings

    image = render_form({}, seed=32)
    serial = TEMPLATE.field("nrc_serial")
    for index, character in zip((0, 1, 3, 4, 5), "12345", strict=True):
        _paste_glyph(image, serial.cells[index], character, font, angle=0, ink=25, offset=(0, 0))
    result = extract_form(_encode(image))
    assert result.nrc_digits["serial"] is None
    assert "digit_gap:nrc_serial" in result.warnings


class _LowConfidenceClassifier:
    def predict_proba(self, normalized: np.ndarray) -> np.ndarray:
        probabilities = np.full((1, 10), 0.01, dtype=np.float32)
        probabilities[0, 1] = 0.6
        probabilities[0, 7] = 0.3
        probabilities /= probabilities.sum()
        return probabilities


def test_extract_warns_on_low_confidence_digit_reads() -> None:
    result = extract_form(
        render_scan(SAMPLE_VALUES, seed=6),
        classifier=_LowConfidenceClassifier(),  # type: ignore[arg-type]
    )
    for field in (
        "nrc_township",
        "nrc_serial",
        "date_of_birth",
        "phone_number",
        "initial_deposit",
    ):
        assert f"digit_low_confidence:{field}" in result.warnings
    assert result.confidence["phone_number"] is not None
    assert result.confidence["phone_number"] < 0.75


def test_extract_withholds_values_when_orientation_is_suspect(tmp_path: Path) -> None:
    reference = tmp_path / "noise.png"
    rng = np.random.default_rng(9)
    Image.fromarray(
        rng.integers(0, 255, size=(TEMPLATE.height, TEMPLATE.width), dtype=np.uint8),
        mode="L",
    ).save(reference)
    template = replace(TEMPLATE, reference_image=reference)
    result = extract_form(render_scan(SAMPLE_VALUES, seed=5), template=template)
    assert result.warnings == ["page_orientation_suspect"]
    for field in ("date_of_birth", "phone_number", "account_type", "initial_deposit"):
        assert result.fields[field] is None
        assert result.confidence[field] is None
    assert result.nrc_digits == {"township": None, "serial": None}


def test_extract_withholds_values_without_reference_image() -> None:
    template = replace(TEMPLATE, reference_image=None)
    result = extract_form(render_scan(SAMPLE_VALUES, seed=5), template=template)
    assert result.warnings == ["page_orientation_unverified"]
    for field in ("date_of_birth", "phone_number", "account_type", "initial_deposit"):
        assert result.fields[field] is None
        assert result.confidence[field] is None
    assert result.nrc_digits == {"township": None, "serial": None}


def test_extract_withholds_values_when_page_frame_is_missing() -> None:
    rng = np.random.default_rng(4)
    noise = rng.integers(240, 256, size=(600, 500), dtype=np.uint8)
    noise[280:320, 230:270] = 20
    result = extract_form(_encode(Image.fromarray(noise, mode="L")))
    assert result.warnings == ["page_frame_not_detected"]
    for field in ("date_of_birth", "phone_number", "account_type", "initial_deposit"):
        assert result.fields[field] is None
        assert result.confidence[field] is None
    assert result.nrc_digits == {"township": None, "serial": None}


V2_MACHINE_VALUES = {
    "date_of_birth": "1990-04-12",
    "form_date": "2026-12-17",
    "minor_date_of_birth": "2015-02-03",
    "currency": "FCY",
    "account_type": "Call",
    "account_type_2": "Savings",
    "account_type_3": "Current",
    "gender": "Female",
    "marital_status": "Married",
    "nationality": "Other",
    "education": "Graduate",
    "occupation": "Self-employed",
    "source_of_income": "Commission",
    "estimated_annual_income": "5-10 Mil",
}


def test_extract_v2_blank_real_reference_has_no_values_or_warnings() -> None:
    template = load_template()
    result = engine_extract_form(template.reference_image, template=template)

    assert result.template_version == "v2-mcb-2026"
    assert result.image["page"]["method"] == "quad"
    assert result.image["page"]["orientation_correlation"] > 0.99
    assert result.warnings == []
    assert set(result.fields) == set(FIELD_ORDER)
    assert set(result.confidence) == set(FIELD_ORDER)
    for name in FIELD_ORDER:
        assert result.fields[name] is None, name
        assert result.confidence[name] is None, name
    assert result.nrc_digits == {"township": None, "serial": None}
    assert len(result.field_boxes) == 43
    assert result.evidence["full_name"]["kind"] == "manual"
    # Date-cells ROIs are inset away from the printed box borders/placeholders.
    for name in ("date_of_birth", "form_date", "minor_date_of_birth"):
        field = template.field(name)
        assert all(cell.width == 16 and cell.height == 16 for cell in field.cells)
        assert result.evidence[name]["raw_digits"] is None


class _NoHandwriting:
    version = "none"

    def __init__(self) -> None:
        self.vocabulary: list[str] = []

    def recognize_line(self, gray: np.ndarray) -> HandwritingReading:
        del gray
        return HandwritingReading(text="", confidence=0.0, windows=0, ink_pixels=0)


def test_extract_v2_synthetic_machine_fields_and_checkboxes() -> None:
    template = load_template()
    values = dict(
        V2_MACHINE_VALUES,
        full_name="Aung Aung",
        phone_number="09123456789",
        nrc_number="12/ABC(N)123456",
    )
    result = engine_extract_form(
        render_scan(values, seed=7, template=template),
        template=template,
        handwriting=_NoHandwriting(),
    )

    assert result.template_version == "v2-mcb-2026"
    for name, expected in V2_MACHINE_VALUES.items():
        assert result.fields[name] == expected, name
        assert result.confidence[name] is not None, name
    # Manual fields, phone and optional deposit are never machine-read on v2.
    for name in (
        "full_name",
        "nrc_number",
        "phone_number",
        "initial_deposit",
        "address",
        "email",
    ):
        assert result.fields[name] is None, name
        assert result.confidence[name] is None, name
    assert result.nrc_digits == {"township": None, "serial": None}
    assert result.evidence["date_of_birth"]["raw_digits"] == "12041990"
    assert result.evidence["form_date"]["raw_digits"] == "17122026"
    assert result.evidence["minor_date_of_birth"]["raw_digits"] == "03022015"
    assert set(result.warnings) <= {"digit_low_confidence:date_of_birth"}
    assert result.image["page"]["method"] == "quad"


def test_extract_v2_photo_uses_local_feature_alignment() -> None:
    template = load_template()
    for index, options in enumerate(
        (
            {"rotate_deg": 0.0, "perspective": 0.50, "crop_ratio": 0.0},
            {"rotate_deg": 90.0, "perspective": 0.35, "crop_ratio": 0.06},
        )
    ):
        result = engine_extract_form(
            render_photo(V2_MACHINE_VALUES, seed=51 + index, template=template, **options),
            template=template,
        )
        assert result.template_version == "v2-mcb-2026"
        assert result.image["page"]["method"] == "feature_homography", index
        assert result.image["page"]["confidence"] is not None
        assert 0.55 <= result.image["page"]["confidence"] <= 0.74
        for warning in (
            "page_frame_not_detected",
            "page_orientation_suspect",
            "page_orientation_unverified",
        ):
            assert warning not in result.warnings, (index, warning)
        for name, expected in V2_MACHINE_VALUES.items():
            if "date" in name:
                # Degraded/photo alignment resampling can blur the narrow date cells;
                # dates are covered by the flat-scan tests and must stay low-confidence
                # when read from a feature-aligned photo.
                if result.fields[name] is not None:
                    assert result.confidence[name] is not None
                    assert result.confidence[name] < 0.75, (index, name)
                continue
            assert result.fields[name] == expected, (index, name, result.fields[name])
            assert result.confidence[name] is not None
            assert result.confidence[name] < 0.75, (index, name)
        assert result.evidence["date_of_birth"]["raw_digits"] is not None


def test_extract_v2_reports_invalid_date_generically() -> None:
    template = load_template()
    result = engine_extract_form(
        render_scan({"date_of_birth": "31-02-2000"}, seed=9, template=template),
        template=template,
    )

    assert result.fields["date_of_birth"] is None
    assert result.confidence["date_of_birth"] is None
    assert result.evidence["date_of_birth"]["raw_digits"] == "31022000"
    assert "date_of_birth_invalid" in result.warnings
    # Other v2 fields are untouched/empty.
    assert result.fields["form_date"] is None
    assert result.fields["account_type"] is None
