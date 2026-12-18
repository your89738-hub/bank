from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest
from PIL import Image

from pipeline.template import (
    DEFAULT_TEMPLATE_PATH,
    PROVISIONAL_TEMPLATE_PATH,
    TemplateError,
    load_template,
    parse_template,
)

PROVISIONAL_PREVIEW = Path(PROVISIONAL_TEMPLATE_PATH).with_name("template_v1_preview.png")


def _raw_provisional_template() -> dict:
    return json.loads(Path(PROVISIONAL_TEMPLATE_PATH).read_text(encoding="utf-8"))


def test_default_template_is_the_real_mcb_v2_layout() -> None:
    template = load_template()

    assert template.version == "v2-mcb-2026"
    assert template.template_id == "openflow-account-opening"
    assert (template.width, template.height) == (1000, 1414)
    assert template.source_path == DEFAULT_TEMPLATE_PATH
    assert template.reference_image is not None
    assert template.reference_image.is_file()
    assert len(template.fields) == 43
    assert "nrc_township" not in template.fields
    assert "initial_deposit" not in template.fields
    assert template.field("full_name").kind == "manual"
    assert template.field("phone_number").kind == "manual"
    assert template.field("nrc_number").kind == "manual"
    assert template.field("date_of_birth").kind == "date_digits"
    assert len(template.field("date_of_birth").cells) == 8
    assert template.field("form_date").kind == "date_digits"
    assert template.field("minor_date_of_birth").kind == "date_digits"
    assert template.field("currency").kind == "checkbox_group"
    assert [value for value, _ in template.field("currency").options] == ["MMK", "FCY"]
    assert [value for value, _ in template.field("account_type").options] == [
        "Savings",
        "Current",
        "Call",
    ]
    assert [
        value for value, _ in template.field("estimated_annual_income").options
    ] == ["<1 Mil", "1-5 Mil", "5-10 Mil", "10-25 Mil", "> 25 Mil"]


def test_provisional_template_still_defines_the_legacy_fixture_fields() -> None:
    template = load_template(PROVISIONAL_TEMPLATE_PATH)

    assert template.version == "v1-provisional"
    assert template.template_id == "openflow-account-opening"
    assert (template.width, template.height) == (1000, 1414)
    assert set(template.fields) == {
        "full_name",
        "nrc_township",
        "nrc_serial",
        "date_of_birth",
        "phone_number",
        "address",
        "account_type",
        "initial_deposit",
    }
    assert len(template.field("date_of_birth").cells) == 8
    assert template.field("date_of_birth").date_format == "DDMMYYYY"
    assert len(template.field("phone_number").cells) == 11
    assert len(template.field("initial_deposit").cells) == 10
    assert len(template.field("nrc_serial").cells) == 6
    assert [value for value, _ in template.field("account_type").options] == [
        "Savings",
        "Current",
    ]
    assert template.field("full_name").kind == "manual"
    assert template.field("address").kind == "manual"


def test_template_loads_from_custom_path(tmp_path: Path) -> None:
    path = tmp_path / "template.json"
    path.write_text(json.dumps(_raw_provisional_template()), encoding="utf-8")
    shutil.copyfile(PROVISIONAL_PREVIEW, tmp_path / "template_v1_preview.png")
    template = load_template(path)
    assert template.source_path == path
    assert template.reference_image == (tmp_path / "template_v1_preview.png").resolve()
    assert template.version == "v1-provisional"


def test_load_template_requires_reference_image(tmp_path: Path) -> None:
    raw = _raw_provisional_template()
    raw.pop("reference_image")
    path = tmp_path / "template.json"
    path.write_text(json.dumps(raw), encoding="utf-8")
    shutil.copyfile(PROVISIONAL_PREVIEW, tmp_path / "template_v1_preview.png")
    with pytest.raises(TemplateError):
        load_template(path)


def test_load_template_rejects_missing_or_mismatched_reference_image(
    tmp_path: Path,
) -> None:
    path = tmp_path / "template.json"
    path.write_text(json.dumps(_raw_provisional_template()), encoding="utf-8")
    with pytest.raises(TemplateError):
        load_template(path)

    Image.new("L", (100, 100), 255).save(tmp_path / "template_v1_preview.png")
    with pytest.raises(TemplateError):
        load_template(path)

    (tmp_path / "template_v1_preview.png").write_bytes(b"not an image")
    with pytest.raises(TemplateError):
        load_template(path)


def test_load_template_missing_file_raises() -> None:
    with pytest.raises(TemplateError):
        load_template("does-not-exist.json")


def test_parse_template_rejects_unknown_kind() -> None:
    raw = _raw_provisional_template()
    raw["fields"]["full_name"]["kind"] = "magic"
    with pytest.raises(TemplateError):
        parse_template(raw)


def test_parse_template_rejects_cell_outside_page() -> None:
    raw = _raw_provisional_template()
    raw["fields"]["phone_number"]["cells"][0]["x"] = 990
    with pytest.raises(TemplateError):
        parse_template(raw)


def test_parse_template_rejects_date_cell_count() -> None:
    raw = _raw_provisional_template()
    raw["fields"]["date_of_birth"]["cells"] = raw["fields"]["date_of_birth"]["cells"][:7]
    with pytest.raises(TemplateError):
        parse_template(raw)


def test_parse_template_rejects_bad_checkbox_group() -> None:
    raw = _raw_provisional_template()
    raw["fields"]["account_type"]["options"] = raw["fields"]["account_type"]["options"][:1]
    with pytest.raises(TemplateError):
        parse_template(raw)
    raw = _raw_provisional_template()
    raw["fields"]["account_type"]["options"][1]["value"] = "Savings"
    with pytest.raises(TemplateError):
        parse_template(raw)


def test_parse_template_rejects_inconsistent_digit_bounds() -> None:
    raw = _raw_provisional_template()
    raw["fields"]["phone_number"]["min_digits"] = 12
    with pytest.raises(TemplateError):
        parse_template(raw)


def test_parse_template_rejects_missing_required_keys() -> None:
    raw = _raw_provisional_template()
    del raw["canonical_size"]
    with pytest.raises(TemplateError):
        parse_template(raw)
    with pytest.raises(TemplateError):
        parse_template({"template_id": "x"})  # type: ignore[arg-type]
