from __future__ import annotations

import json
from pathlib import Path

import pytest

from pipeline.evaluate import evaluate_manifest, load_manifest, main
from pipeline.template import PROVISIONAL_TEMPLATE_PATH, load_template
from tools.synthetic_form import render_scan

PROVISIONAL_TEMPLATE = load_template(PROVISIONAL_TEMPLATE_PATH)

SAMPLE_VALUES = {
    "nrc_township": "12",
    "nrc_serial": "123456",
    "date_of_birth": "1990-04-12",
    "phone_number": "09123456789",
    "account_type": "Savings",
    "initial_deposit": 50000,
}


def _write_manifest(tmp_path: Path, rows: list[dict]) -> Path:
    manifest = tmp_path / "manifest.jsonl"
    manifest.write_text(
        "\n".join(json.dumps(row) for row in rows) + "\n",
        encoding="utf-8",
    )
    return manifest


def test_evaluate_manifest_reports_raw_per_field_accuracy(tmp_path: Path) -> None:
    (tmp_path / "forms").mkdir()
    rows = []
    for index, account_type in enumerate(("Savings", "Current")):
        values = dict(SAMPLE_VALUES)
        values["account_type"] = account_type
        image_path = tmp_path / "forms" / f"{index}.png"
        image_path.write_bytes(render_scan(values, seed=index + 1))
        rows.append(
            {
                "image": f"forms/{index}.png",
                "labels": {
                    "nrc_number": "12/ABC(N)123456",
                    "date_of_birth": "1990-04-12",
                    "phone_number": "09123456789",
                    "initial_deposit": 50000,
                    "account_type": account_type,
                },
            }
        )
    manifest = _write_manifest(tmp_path, rows)
    report = evaluate_manifest(manifest, template=PROVISIONAL_TEMPLATE)

    assert report["total_forms"] == 2
    assert report["extraction_errors"] == []
    assert report["threshold_applied"] is False
    assert "D28" in report["note"]
    assert report["template_version"] == "v1-provisional"
    detection = report["field_box_detection"]
    assert detection["total"] == 2
    assert detection["detected"] == 2
    assert detection["rate"] == 1.0
    assert detection["methods"]["quad"] == 2
    assert detection["mean_confidence"] > 0.8
    for name in (
        "date_of_birth",
        "phone_number",
        "initial_deposit",
        "nrc_township",
        "nrc_serial",
    ):
        assert report["digits"][name]["labelled"] == 2
        assert report["digits"][name]["correct"] == 2, name
        assert report["digits"][name]["accuracy"] == 1.0
    account = report["checkbox_vocabulary"]["account_type"]
    assert account["labelled"] == 2
    assert account["correct"] == 2
    assert account["accuracy"] == 1.0
    assert account["confusion"] == {
        "Savings": {"Savings": 1},
        "Current": {"Current": 1},
    }
    assert report["manual_fields_not_scored"] == ["full_name", "address", "branch"]
    assert report["performance"]["forms_timed"] == 2
    assert report["performance"]["mean_total_ms"] > 0


def test_evaluate_manifest_scores_wrong_and_skips_unlabelled(tmp_path: Path) -> None:
    image_path = tmp_path / "blank.png"
    image_path.write_bytes(render_scan({}, seed=3))
    manifest = _write_manifest(
        tmp_path,
        [
            {
                "image": "blank.png",
                "labels": {
                    "date_of_birth": "12/04/1990",
                    "phone_number": "09999999999",
                    "initial_deposit": "12345",
                    "account_type": "Current",
                },
            }
        ],
    )
    report = evaluate_manifest(manifest, template=PROVISIONAL_TEMPLATE)
    assert report["total_forms"] == 1
    assert report["digits"]["date_of_birth"] == {
        "labelled": 1,
        "correct": 0,
        "accuracy": 0.0,
    }
    assert report["digits"]["phone_number"]["correct"] == 0
    assert report["digits"]["initial_deposit"]["correct"] == 0
    assert report["digits"]["nrc_township"]["labelled"] == 0
    assert report["digits"]["nrc_township"]["accuracy"] is None
    account = report["checkbox_vocabulary"]["account_type"]
    assert account["correct"] == 0
    assert account["confusion"] == {"Current": {"__none__": 1}}


def test_evaluate_manifest_records_extraction_errors(tmp_path: Path) -> None:
    manifest = _write_manifest(
        tmp_path,
        [{"image": "missing.png", "labels": {"account_type": "Savings"}}],
    )
    report = evaluate_manifest(manifest, template=PROVISIONAL_TEMPLATE)
    assert report["total_forms"] == 1
    assert len(report["extraction_errors"]) == 1
    assert report["field_box_detection"]["detected"] == 0
    assert report["field_box_detection"]["rate"] == 0.0
    assert report["checkbox_vocabulary"]["account_type"]["labelled"] == 0


def test_evaluate_manifest_accepts_explicit_nrc_groups(tmp_path: Path) -> None:
    image_path = tmp_path / "form.png"
    image_path.write_bytes(render_scan(SAMPLE_VALUES, seed=4))
    manifest = _write_manifest(
        tmp_path,
        [
            {
                "image": "form.png",
                "labels": {"nrc_township": "12", "nrc_serial": "123456"},
            }
        ],
    )
    report = evaluate_manifest(manifest, template=PROVISIONAL_TEMPLATE)
    assert report["digits"]["nrc_township"]["accuracy"] == 1.0
    assert report["digits"]["nrc_serial"]["accuracy"] == 1.0


def test_evaluate_manifest_scores_v2_machine_fields(tmp_path: Path) -> None:
    template = load_template()
    image_path = tmp_path / "form.png"
    values = {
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
    image_path.write_bytes(render_scan(values, seed=7, template=template))
    manifest = _write_manifest(
        tmp_path,
        [{"image": "form.png", "labels": values}],
    )
    report = evaluate_manifest(manifest, template=template)

    assert report["extraction_errors"] == []
    assert report["template_version"] == "v2-mcb-2026"
    for name in ("date_of_birth", "form_date", "minor_date_of_birth"):
        assert report["digits"][name] == {
            "labelled": 1,
            "correct": 1,
            "accuracy": 1.0,
        }
    for name in (
        "currency",
        "account_type",
        "account_type_2",
        "account_type_3",
        "gender",
        "marital_status",
        "nationality",
        "education",
        "occupation",
        "source_of_income",
        "estimated_annual_income",
    ):
        assert report["checkbox_vocabulary"][name]["correct"] == 1, name
        assert report["checkbox_vocabulary"][name]["accuracy"] == 1.0
    assert report["checkbox_vocabulary"]["account_type"]["confusion"] == {
        "Call": {"Call": 1}
    }
    assert "full_name" in report["manual_fields_not_scored"]


def test_load_manifest_validates_lines(tmp_path: Path) -> None:
    bad_json = tmp_path / "bad.jsonl"
    bad_json.write_text("{not json}\n", encoding="utf-8")
    with pytest.raises(ValueError):
        load_manifest(bad_json)
    missing_image = tmp_path / "missing.jsonl"
    missing_image.write_text(json.dumps({"labels": {}}) + "\n", encoding="utf-8")
    with pytest.raises(ValueError):
        load_manifest(missing_image)
    bad_labels = tmp_path / "bad_labels.jsonl"
    bad_labels.write_text(json.dumps({"image": "x.png", "labels": []}) + "\n", encoding="utf-8")
    with pytest.raises(TypeError):
        load_manifest(bad_labels)
    with pytest.raises(FileNotFoundError):
        load_manifest(tmp_path / "nope.jsonl")


def test_evaluate_cli_writes_report(tmp_path: Path, capsys: pytest.CaptureFixture) -> None:
    image_path = tmp_path / "form.png"
    image_path.write_bytes(render_scan(SAMPLE_VALUES, seed=5))
    manifest = _write_manifest(
        tmp_path,
        [
            {
                "image": "form.png",
                "labels": {
                    "date_of_birth": "1990-04-12",
                    "phone_number": "09123456789",
                    "initial_deposit": 50000,
                    "account_type": "Savings",
                },
            }
        ],
    )
    output = tmp_path / "report.json"
    exit_code = main(
        [
            "--manifest",
            str(manifest),
            "--template",
            str(PROVISIONAL_TEMPLATE_PATH),
            "--output",
            str(output),
        ]
    )
    assert exit_code == 0
    written = json.loads(output.read_text(encoding="utf-8"))
    assert written["total_forms"] == 1
    assert json.loads(capsys.readouterr().out)["total_forms"] == 1
    assert main(["--manifest", str(tmp_path / "missing.jsonl")]) == 2
