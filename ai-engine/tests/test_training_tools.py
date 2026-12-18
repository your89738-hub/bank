from __future__ import annotations

import json
import zipfile
from pathlib import Path

import cv2
import numpy as np
from PIL import Image

from pipeline.checkbox import active_calibration
from pipeline.handwriting import HandwritingRecognizer
from tools import calibrate_checkbox, retrain_digit_model, train_handwriting_model
from tools.synthetic_form import render_blank


def _png_bytes(gray: np.ndarray) -> bytes:
    success, encoded = cv2.imencode(".png", gray)
    assert success
    return encoded.tobytes()


def test_digit_retrain_reads_export_groups_forms_and_saves_candidate(tmp_path: Path) -> None:
    template_line = np.asarray(render_blank(), dtype=np.uint8)
    digit_crop = template_line[:40, :40].copy()
    with zipfile.ZipFile(tmp_path / "export.zip", "w") as archive:
        lines = []
        for index in range(6):
            crop = f"crops/d{index}.png"
            archive.writestr(crop, _png_bytes(digit_crop))
            lines.append(
                json.dumps(
                    {
                        "sample_id": f"SMP-{index}",
                        "form_id": f"FRM-{index}",
                        "field": "date_of_birth",
                        "kind": "digit",
                        "label": str(index % 10),
                        "crop": crop,
                    }
                )
            )
        lines.append(json.dumps({"kind": "checkbox", "crop": "missing"}))
        archive.writestr("manifest.jsonl", "\n".join(lines) + "\n")
    samples = retrain_digit_model.load_digit_samples(tmp_path / "export.zip")
    assert len(samples) == 6
    train, holdout = retrain_digit_model.split_by_form(samples)
    assert train and holdout
    assert {s.form_id for s in train}.isdisjoint({s.form_id for s in holdout})
    output = tmp_path / "candidate.npz"
    assert retrain_digit_model.main(
        ["--export", str(tmp_path / "export.zip"), "--output", str(output), "--epochs", "1", "--hidden", "8"]
    ) == 0
    assert output.is_file()
    with np.load(output, allow_pickle=False) as data:
        assert data["W1"].shape == (784, 8)
        assert data["W2"].shape == (8, 10)
    empty = tmp_path / "empty.zip"
    with zipfile.ZipFile(empty, "w") as archive:
        archive.writestr("manifest.jsonl", "")
    assert retrain_digit_model.main(["--export", str(empty)]) == 2


def test_checkbox_calibration_ratios_and_artifact(tmp_path: Path) -> None:
    calibration, metrics = calibrate_checkbox.calibrate_ratios([0.04, 0.05], [0.0, 0.005])
    assert calibration.ink_threshold == 0.0225
    assert metrics["positive_samples"] == 2
    assert metrics["source"] == "approved_pool"
    default, metrics = calibrate_checkbox.calibrate_ratios([])
    assert default.ink_threshold == 0.03
    assert metrics["source"] == "default"
    positive = calibrate_checkbox.calibrate_ratios([0.2, 0.3])
    assert positive[0].ink_threshold == 0.03
    image = np.zeros((40, 40), dtype=np.uint8)
    image[10:30, 10:30] = 20
    treat = Image.fromarray(image)
    treat.save(tmp_path / "negative.png")
    output = tmp_path / "calibration.json"
    assert calibrate_checkbox.main(
        ["--negative-image", str(tmp_path / "negative.png"), "--output", str(output)]
    ) == 0
    assert json.loads(output.read_text(encoding="utf-8"))["version"] == "checkbox-calibration-v1"
    assert active_calibration().ink_threshold == 0.03
    zip_path = tmp_path / "export.zip"
    with zipfile.ZipFile(zip_path, "w") as archive:
        archive.writestr("manifest.jsonl", "\n".join([
            json.dumps({"kind": "checkbox", "crop": "crops/c.png"}),
            json.dumps({"kind": "digit", "crop": "x"}),
        ]))
        archive.writestr("crops/c.png", _png_bytes(image))
    ratios = calibrate_checkbox.load_export_ratios(zip_path)
    assert len(ratios) == 1 and ratios[0] > 0


def test_handwriting_training_builds_loadable_artifact(tmp_path: Path) -> None:
    fonts = train_handwriting_model.discover_fonts()
    if not fonts:
        import pytest

        pytest.skip("no Myanmar system font available")
    gray = train_handwriting_model.render_line("???", fonts[0], seed=1)
    assert gray.shape == (32, 48)
    x, y, lines = train_handwriting_model.build_synthetic_dataset(
        [fonts[0]], words=("???", "??????"), variants=1, seed=1
    )
    assert lines == 2
    assert x.shape[1] == 512
    assert y.shape[0] == x.shape[0]
    weights, metrics = train_handwriting_model.train_model(
        x, y, classes=len(train_handwriting_model.VOCABULARY), hidden=8, epochs=1, batch=32
    )
    assert metrics["windows"] == x.shape[0]
    output = tmp_path / "handwriting.npz"
    train_handwriting_model.save_model(
        output, weights, train_handwriting_model.VOCABULARY, metrics=metrics, hidden=8
    )
    recognizer = HandwritingRecognizer(output)
    assert recognizer.version == "handwriting-line-v1"
    pool = tmp_path / "pool.zip"
    with zipfile.ZipFile(pool, "w") as archive:
        crop = _png_bytes(gray)
        archive.writestr("crops/h.png", crop)
        archive.writestr(
            "manifest.jsonl",
            json.dumps(
                {
                    "kind": "handwriting",
                    "label": "???",
                    "crop": "crops/h.png",
                    "sample_id": "SMP-1",
                    "form_id": "FRM-1",
                    "field": "full_name",
                }
            )
            + "\n",
        )
    px, py, pooled = train_handwriting_model.build_pool_dataset(pool)
    assert pooled == 1
    assert px.shape[0] == py.shape[0]
