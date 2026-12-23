from __future__ import annotations

import json
from pathlib import Path

import pytest
from PIL import Image, ImageDraw, ImageFont

from pipeline.template import load_template
from training.import_roboflow_yolo import (
    RoboflowExportError,
    import_export,
    read_yolo_export,
)
from training.prepare_recognition_dataset import split_for


def _box_line(box, width: int, height: int, class_id: int) -> str:
    xc = (box.x + box.x2) / 2 / width
    yc = (box.y + box.y2) / 2 / height
    w = (box.x2 - box.x) / width
    h = (box.y2 - box.y) / height
    return f"{class_id} {xc:.6f} {yc:.6f} {w:.6f} {h:.6f}"


def _make_image(tmp_path: Path, values: dict[str, str]) -> tuple[Path, int, int]:
    template = load_template()
    image = Image.open(template.reference_image).convert("L")
    draw = ImageDraw.Draw(image)
    font = ImageFont.load_default(size=24)
    for field, text in values.items():
        box = template.field(field).box
        draw.text((box.x + 2, box.y + 1), text, fill=20, font=font)
    path = tmp_path / "form.png"
    image.save(path)
    return path, image.width, image.height


def _export(tmp_path: Path, image: Path, width: int, height: int, names: list[str]) -> Path:
    template = load_template()
    root = tmp_path / "export"
    images = root / "train" / "images"
    labels = root / "train" / "labels"
    images.mkdir(parents=True)
    labels.mkdir(parents=True)
    (images / image.name).write_bytes(image.read_bytes())
    lines = [
        _box_line(template.field("full_name").box, width, height, names.index("full_name")),
        _box_line(template.field("address").box, width, height, names.index("address")),
        _box_line(template.field("gender").options[0][1], width, height, names.index("gender")),
    ]
    (labels / f"{image.stem}.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
    (root / "data.yaml").write_text(
        "\n".join(
            [
                "train: train/images",
                f"nc: {len(names)}",
                f"names: {names!r}",
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    return root


def _transcriptions(tmp_path: Path, rows: list[dict]) -> Path:
    path = tmp_path / "manifest.jsonl"
    path.write_text(
        "\n".join(json.dumps(row, ensure_ascii=False) for row in rows) + "\n",
        encoding="utf-8",
    )
    return path


def test_yolo_import_crops_boxes_and_joins_transcriptions(tmp_path: Path) -> None:
    image, width, height = _make_image(tmp_path, {"full_name": "Aung", "address": "No 12"})
    export = _export(tmp_path, image, width, height, ["full_name", "address", "gender"])
    manifest = _transcriptions(
        tmp_path,
        [{"image": "train/images/form.png", "labels": {"full_name": "Aung"}}],
    )
    output = tmp_path / "out"

    stats = import_export(
        export, output, transcriptions=manifest, template=load_template()
    )

    assert stats["lines_total"] == 1
    assert stats["skipped"]["non_handwriting_class"] == 1
    assert stats["skipped"]["no_transcription"] == 1
    assert stats["forms_used"] == 1
    lines = []
    for split in ("train", "val", "test"):
        for line in (output / f"rec_gt_{split}.txt").read_text(encoding="utf-8").splitlines():
            path, label = line.split("\t")
            assert (output / path).is_file()
            lines.append(label)
    assert lines == ["Aung"]
    assert "Aung" not in (output / "dataset_stats.json").read_text(encoding="utf-8")
    assert "A" in (output / "my_dict.txt").read_text(encoding="utf-8").splitlines()


def test_class_as_label_and_regroup_keep_one_form_together(tmp_path: Path) -> None:
    template = load_template()
    root = tmp_path / "export2"
    images = root / "train" / "images"
    labels = root / "train" / "labels"
    images.mkdir(parents=True)
    labels.mkdir(parents=True)
    reference = Image.open(template.reference_image).convert("L")
    draw = ImageDraw.Draw(reference)
    draw.text((template.field("full_name").box.x + 2, template.field("full_name").box.y + 1), "Aung", fill=20)
    for name in ("FORM1_a.png", "FORM1_b.png", "FORM2_a.png"):
        reference.save(images / name)
        (labels / f"{Path(name).stem}.txt").write_text(
            _box_line(template.field("full_name").box, reference.width, reference.height, 0)
            + "\n",
            encoding="utf-8",
        )
    (root / "data.yaml").write_text(
        "train: train/images\nval: train/images\nnc: 1\nnames: ['full_name']\n",
        encoding="utf-8",
    )
    manifest = _transcriptions(
        tmp_path,
        [
            {"image": "train/images/FORM1_a.png", "labels": {"full_name": "A1"}},
            {"image": "train/images/FORM1_b.png", "labels": {"full_name": "A2"}},
            {"image": "train/images/FORM2_a.png", "labels": {"full_name": "B1"}},
        ],
    )
    output = tmp_path / "out2"

    import_export(
        root,
        output,
        transcriptions=manifest,
        template=template,
        regroup=True,
        form_pattern=r"^(FORM\d+)",
    )

    locations = {}
    for split in ("train", "val", "test"):
        for line in (output / f"rec_gt_{split}.txt").read_text(encoding="utf-8").splitlines():
            _, label = line.split("\t")
            locations[label] = split
    assert locations["A1"] == locations["A2"] == split_for("FORM1")
    assert locations["B1"] == split_for("FORM2")


def test_yolo_import_requires_text_and_a_valid_export(tmp_path: Path) -> None:
    image, width, height = _make_image(tmp_path, {"full_name": "Aung"})
    export = _export(tmp_path, image, width, height, ["full_name", "address", "gender"])
    with pytest.raises(RoboflowExportError, match="transcriptions"):
        import_export(export, tmp_path / "out", template=load_template())
    with pytest.raises(RoboflowExportError, match="data.yaml"):
        read_yolo_export(tmp_path / "missing")
    bad = tmp_path / "bad"
    bad.mkdir()
    (bad / "data.yaml").write_text("train: missing/images\n", encoding="utf-8")
    with pytest.raises(RoboflowExportError):
        read_yolo_export(bad)
    manifest = _transcriptions(tmp_path, [{"image": "train/images/form.png", "labels": {"full_name": "Aung"}}])
    (export / "train" / "labels" / "form.txt").write_text("0 0.5 0.5\n", encoding="utf-8")
    with pytest.raises(RoboflowExportError, match="expected 5"):
        import_export(export, tmp_path / "out3", transcriptions=manifest, template=load_template())
