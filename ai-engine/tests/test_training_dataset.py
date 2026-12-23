from __future__ import annotations

import json
import zipfile
from pathlib import Path

import pytest
from PIL import Image, ImageDraw, ImageFont

from pipeline.template import load_template
from training.prepare_recognition_dataset import (
    load_manifest,
    prepare_dataset,
    prepare_from_pool_export,
    split_for,
)


def _form_with_text(tmp_path: Path, values: dict[str, str], name: str = "form.png") -> Path:
    template = load_template()
    image = Image.open(template.reference_image).convert("L")
    draw = ImageDraw.Draw(image)
    font = ImageFont.load_default(size=24)
    for field, text in values.items():
        box = template.field(field).box
        draw.text((box.x + 4, box.y + 1), text, fill=20, font=font)
    path = tmp_path / name
    image.save(path)
    return path


def _manifest(tmp_path: Path, rows: list[dict]) -> Path:
    path = tmp_path / "manifest.jsonl"
    path.write_text(
        "\n".join(json.dumps(row, ensure_ascii=False) for row in rows) + "\n",
        encoding="utf-8",
    )
    return path


def test_splits_are_deterministic_and_validated() -> None:
    assert split_for("FRM-1") == split_for("FRM-1")
    assert split_for("FRM-1") in {"train", "val", "test"}
    with pytest.raises(ValueError):
        split_for("x", train_ratio=0.9, val_ratio=0.2)
    with pytest.raises(ValueError):
        split_for("x", train_ratio=0.0)


def test_prepare_dataset_writes_crops_labels_dictionary_and_counts_only(tmp_path: Path) -> None:
    template = load_template()
    form = _form_with_text(tmp_path, {"full_name": "Aung", "address": "No 12"})
    manifest = _manifest(
        tmp_path,
        [{"image": form.name, "labels": {"full_name": "Aung", "address": "No 12"}}],
    )
    output = tmp_path / "out"

    stats = prepare_dataset(manifest, output, template=template)

    assert stats["manifest_forms"] == 1
    assert stats["forms_used"] == 1
    assert stats["lines_total"] == 2
    assert stats["skipped"] == {}
    lines: list[tuple[str, str]] = []
    for split in ("train", "val", "test"):
        label_file = output / f"rec_gt_{split}.txt"
        for line in label_file.read_text(encoding="utf-8").splitlines():
            path, label = line.split("\t")
            lines.append((path, label))
            assert (output / path).is_file()
            assert path.startswith(f"lines/{split}/")
    assert sorted(label for _, label in lines) == ["Aung", "No 12"]
    splits = {path.split("/")[1] for path, _ in lines}
    assert len(splits) == 1  # same form -> same split for every field
    dictionary = (output / "my_dict.txt").read_text(encoding="utf-8").splitlines()
    assert "A" in dictionary and "u" in dictionary and "1" in dictionary
    saved = (output / "dataset_stats.json").read_text(encoding="utf-8")
    assert "Aung" not in saved and "No 12" not in saved


def test_prepare_dataset_skips_unreliable_pages_unknown_and_long_labels(tmp_path: Path) -> None:
    template = load_template()
    tiny = Image.new("L", (120, 120), 255)
    tiny_path = tmp_path / "tiny.png"
    tiny.save(tiny_path)
    form = _form_with_text(tmp_path, {"full_name": "Aung"})
    manifest = _manifest(
        tmp_path,
        [
            {"image": tiny_path.name, "labels": {"full_name": "Aung"}},
            {"image": form.name, "labels": {"full_name": "x" * 400}},
            {"image": "missing.png", "labels": {"full_name": "Aung"}},
        ],
    )
    output = tmp_path / "out"

    stats = prepare_dataset(manifest, output, template=template)

    assert stats["lines_total"] == 0
    assert stats["skipped"]["page_unreliable"] == 1
    assert stats["skipped"]["missing_image"] == 1


def test_prepare_refuses_to_write_inside_the_repository(tmp_path: Path) -> None:
    form = _form_with_text(tmp_path, {"full_name": "Aung"})
    manifest = _manifest(tmp_path, [{"image": form.name, "labels": {"full_name": "Aung"}}])

    with pytest.raises(ValueError, match="inside the repository"):
        prepare_dataset(manifest, Path(__file__).resolve().parents[2] / "ai-engine" / "var-test-out")


def test_load_manifest_validates_rows(tmp_path: Path) -> None:
    good = _manifest(tmp_path, [{"image": "a.png", "labels": {"full_name": "A"}}])
    records = load_manifest(good)
    assert records[0][1] == tmp_path / "a.png"
    bad = tmp_path / "bad.jsonl"
    bad.write_text("not json\n", encoding="utf-8")
    with pytest.raises(ValueError):
        load_manifest(bad)
    bad.write_text(json.dumps({"labels": {}}) + "\n", encoding="utf-8")
    with pytest.raises(ValueError):
        load_manifest(bad)
    bad.write_text(json.dumps({"image": "a.png", "labels": []}) + "\n", encoding="utf-8")
    with pytest.raises(TypeError):
        load_manifest(bad)


def _pool_export(tmp_path: Path, form_image: Path) -> Path:
    template = load_template()
    array = __import__("numpy").asarray(Image.open(form_image).convert("L"))
    export = tmp_path / "approved.zip"
    with zipfile.ZipFile(export, "w") as archive:
        rows = []
        for index, (field, label) in enumerate((("full_name", "Aung"), ("address", "No 12"))):
            box = template.field(field).box
            roi = array[box.y : box.y2, box.x : box.x2]
            ok, encoded = __import__("cv2").imencode(".png", roi)
            assert ok
            crop = f"crops/{index}.png"
            archive.writestr(crop, encoded.tobytes())
            rows.append(
                json.dumps(
                    {
                        "sample_id": f"SMP-{index}",
                        "form_id": "FRM-1",
                        "field": field,
                        "kind": "handwriting",
                        "label": label,
                        "crop": crop,
                    }
                )
            )
        rows.append(
            json.dumps(
                {
                    "sample_id": "SMP-9",
                    "form_id": "FRM-1",
                    "field": "date_of_birth",
                    "kind": "digit",
                    "label": "4",
                    "crop": "crops/0.png",
                }
            )
        )
        rows.append(
            json.dumps(
                {
                    "sample_id": "SMP-10",
                    "form_id": "FRM-1",
                    "field": "full_name",
                    "kind": "handwriting",
                    "label": "",
                    "crop": "crops/0.png",
                }
            )
        )
        archive.writestr("manifest.jsonl", "\n".join(rows) + "\n")
    return export


def test_prepare_from_approved_pool_export_uses_handwriting_only(tmp_path: Path) -> None:
    form = _form_with_text(tmp_path, {"full_name": "Aung", "address": "No 12"})
    export = _pool_export(tmp_path, form)
    output = tmp_path / "pool-out"

    stats = prepare_from_pool_export(export, output, template=load_template())

    assert stats["lines_total"] == 2
    assert stats["skipped"]["not_handwriting"] == 1
    assert stats["skipped"]["invalid_manifest_row"] == 1
    assert stats["forms_used"] == 1
    labels = []
    for split in ("train", "val", "test"):
        for line in (output / f"rec_gt_{split}.txt").read_text(encoding="utf-8").splitlines():
            path, label = line.split("\t")
            assert (output / path).is_file()
            labels.append(label)
    assert sorted(labels) == ["Aung", "No 12"]
    assert "Aung" not in (output / "dataset_stats.json").read_text(encoding="utf-8")

    empty = tmp_path / "empty.zip"
    with zipfile.ZipFile(empty, "w") as archive:
        archive.writestr("other.txt", "x")
    with pytest.raises(ValueError, match="manifest"):
        prepare_from_pool_export(empty, tmp_path / "empty-out", template=load_template())
