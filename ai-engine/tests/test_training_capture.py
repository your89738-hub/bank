from __future__ import annotations

import io
from pathlib import Path

from PIL import Image

from pipeline.extract import ENGINE_VERSION, extract_form
from pipeline.handwriting import HANDWRITING_FIELDS, HandwritingRecognizer
from pipeline.template import PROVISIONAL_TEMPLATE_PATH, load_template
from pipeline.training_capture import capture_training_samples
from tools.synthetic_form import render_scan
from tools.train_handwriting_model import discover_fonts, render_line

PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
V2_VALUES = {
    "date_of_birth": "1990-04-12",
    "account_type": "Savings",
    "currency": "MMK",
    "gender": "Male",
}


def test_capture_crops_consented_manual_checkbox_and_skips_excluded() -> None:
    template = load_template()
    scan = render_scan(V2_VALUES, seed=5, template=template)
    fields = {
        **V2_VALUES,
        "full_name": "Aung Aung",
        "address": "No. 12",
        "phone_number": "09771234567",
        "nrc_number": "12/ABC(N)123456",
        "gender": "Invalid value",
    }
    candidates = capture_training_samples(scan, fields, template=template)
    by_key = {(item["field"], item["kind"]): item for item in candidates}
    assert ("full_name", "handwriting") in by_key
    assert ("address", "handwriting") in by_key
    assert ("date_of_birth", "handwriting") not in by_key
    assert ("phone_number", "handwriting") not in by_key
    assert ("nrc_number", "handwriting") not in by_key
    assert ("account_type", "checkbox") in by_key
    assert ("currency", "checkbox") in by_key
    assert ("gender", "checkbox") not in by_key
    assert by_key[("account_type", "checkbox")]["label"] == "Savings"
    assert by_key[("full_name", "handwriting")]["label"] == "Aung Aung"
    for item in candidates:
        assert item["kind"] in {"handwriting", "checkbox", "digit"}
        if item["kind"] == "handwriting":
            assert item["field"] in HANDWRITING_FIELDS
        assert item["crop_png"].startswith(PNG_SIGNATURE)
    assert capture_training_samples(scan, {}, template=template) == []


def test_capture_provisional_single_digit_integer_field() -> None:
    template = load_template(PROVISIONAL_TEMPLATE_PATH)
    scan = render_scan({"phone_number": "7"}, seed=2, template=template)
    candidates = capture_training_samples(scan, {"phone_number": "7"}, template=template)
    assert len(candidates) == 1
    assert candidates[0]["kind"] == "digit"
    assert candidates[0]["label"] == "7"
    assert capture_training_samples(scan, {"phone_number": "77"}, template=template) == []


def test_capture_returns_empty_when_page_alignment_is_unreliable() -> None:
    template = load_template()
    tiny = Image.new("L", (120, 120), 255)
    buffer = io.BytesIO()
    tiny.save(buffer, format="PNG")
    assert capture_training_samples(buffer.getvalue(), {"full_name": "Aung"}, template=template) == []


def test_handwriting_extraction_suggests_only_selected_field_and_returns_version() -> None:
    assert ENGINE_VERSION == "openflow-ai-0.7.0"
    template = load_template()
    fonts = discover_fonts()
    if not fonts:
        import pytest

        pytest.skip("no Myanmar system font available")
    font = next((path for path in fonts if path.name == "mmrtext.ttf"), fonts[0])
    reference = Image.open(template.reference_image).convert("L")
    box = template.field("full_name").box
    line = render_line("???", font, height=box.height, seed=1)
    image = reference.copy()
    image.paste(Image.fromarray(line), (box.x, box.y))
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    myanmar_model = (
        Path(__file__).resolve().parent.parent / "models" / "handwriting_line_v1.npz"
    )
    result = extract_form(
        buffer.getvalue(),
        template=template,
        handwriting=HandwritingRecognizer(myanmar_model),
    )
    assert result.engine_version == "openflow-ai-0.7.0"
    assert result.fields["full_name"] == "???"
    assert result.confidence["full_name"] is not None
    assert result.confidence["full_name"] > 0.4
    assert "handwriting_suggested:full_name" in result.warnings
    assert all(
        warning.startswith("handwriting_suggested:full_name")
        for warning in result.warnings
        if warning.startswith("handwriting_suggested:")
    )
    assert result.evidence["full_name"]["handwriting"]["text"] == "???"
    assert result.fields["address"] is None
