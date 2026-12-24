from __future__ import annotations

import csv
import json
from pathlib import Path

import cv2
import numpy as np
import pytest

from training.import_lines import import_lines, read_samples
from training.prepare_recognition_dataset import split_for


def _line(path: Path, text: str = "Aung") -> Path:
    image = np.full((32, 96), 250, dtype=np.uint8)
    cv2.putText(image, text, (4, 24), cv2.FONT_HERSHEY_SIMPLEX, 0.7, 20, 2)
    path.parent.mkdir(parents=True, exist_ok=True)
    assert cv2.imwrite(str(path), image)
    return path


def test_csv_and_jsonl_rows_are_read_with_groups(tmp_path: Path) -> None:
    _line(tmp_path / "lines" / "a.png")
    _line(tmp_path / "lines" / "b.png")
    csv_path = tmp_path / "lines.csv"
    with csv_path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(["image", "text", "group"])
        writer.writerow(["lines/a.png", "Aung", "writer-1"])
        writer.writerow(["lines/b.png", "Kyaw", ""])
        writer.writerow(["lines/missing.png", "", "writer-1"])
    rows = read_samples(csv_path)
    assert len(rows) == 2
    assert rows[0].group == "writer-1"
    assert rows[1].group == "lines"  # parent folder fallback

    jsonl = tmp_path / "lines.jsonl"
    jsonl.write_text(
        json.dumps({"image": "lines/a.png", "text": "Aung", "group": "w1"}) + "\n",
        encoding="utf-8",
    )
    assert read_samples(jsonl)[0].text == "Aung"


def test_import_splits_by_group_and_writes_labels(tmp_path: Path) -> None:
    rows = []
    for index, group in enumerate(("writer-1", "writer-1", "writer-2", "writer-3")):
        _line(tmp_path / "lines" / f"{index}.png", text=f"Name{index}")
        rows.append({"image": f"lines/{index}.png", "text": f"Name{index}", "group": group})
    source = tmp_path / "lines.jsonl"
    source.write_text(
        "\n".join(json.dumps(row) for row in rows) + "\n", encoding="utf-8"
    )
    output = tmp_path / "out"

    stats = import_lines(source, output)

    assert stats["lines_total"] == 4
    assert stats["manifest_forms"] == 3
    assert stats["forms_used"] == 3
    labels_by_split: dict[str, list[str]] = {}
    for split in ("train", "val", "test"):
        labels = []
        for line in (output / f"rec_gt_{split}.txt").read_text(encoding="utf-8").splitlines():
            relative, label = line.split("\t")
            assert (output / relative).is_file()
            labels.append(label)
        labels_by_split[split] = labels
    location = {
        label: split for split, labels in labels_by_split.items() for label in labels
    }
    assert location["Name0"] == location["Name1"] == split_for("writer-1")
    assert "Name0" not in (output / "dataset_stats.json").read_text(encoding="utf-8")
    assert "N" in (output / "my_dict.txt").read_text(encoding="utf-8").splitlines()


def test_import_validates_input_and_output_location(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        read_samples(tmp_path / "missing.csv")
    bad = tmp_path / "bad.csv"
    bad.write_text("image\na.png\n", encoding="utf-8")
    with pytest.raises(ValueError, match="image and text"):
        read_samples(bad)
    empty = tmp_path / "empty.csv"
    empty.write_text("image,text\nmissing.png,\n", encoding="utf-8")
    with pytest.raises(ValueError, match="no usable"):
        read_samples(empty)
    image = _line(tmp_path / "lines" / "a.png")
    source = tmp_path / "ok.csv"
    source.write_text(f"image,text\n{image.as_posix()},Aung\n", encoding="utf-8")
    repository = Path(__file__).resolve().parents[2]
    with pytest.raises(ValueError, match="inside the repository"):
        import_lines(source, repository / "line-out")


def test_import_skips_empty_and_corrupt_images(tmp_path: Path) -> None:
    _line(tmp_path / "lines" / "good.png")
    (tmp_path / "lines" / "empty.png").write_bytes(b"")
    (tmp_path / "lines" / "broken.png").write_bytes(b"not an image")
    source = tmp_path / "lines.csv"
    source.write_text(
        "image,text,group\n"
        "lines/good.png,Aung,w1\n"
        "lines/empty.png,Aung,w1\n"
        "lines/broken.png,Aung,w1\n",
        encoding="utf-8",
    )
    stats = import_lines(source, tmp_path / "out")
    assert stats["lines_total"] == 1
    assert stats["skipped"]["empty_image"] == 1
    assert stats["skipped"]["undecodable_image"] == 1
