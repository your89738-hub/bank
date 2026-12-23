from __future__ import annotations

import csv
from pathlib import Path

import cv2
import numpy as np
import pytest

from training.convert_iam_words import (
    convert_iam_words,
    find_words_dir,
    find_words_file,
    main,
    parse_words,
)


def _image(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    image = np.full((32, 96), 250, dtype=np.uint8)
    cv2.putText(image, "Word", (4, 24), cv2.FONT_HERSHEY_SIMPLEX, 0.7, 20, 2)
    assert cv2.imwrite(str(path), image)


def _tree(tmp_path: Path) -> Path:
    root = tmp_path / "iam_words"
    _image(root / "words" / "g05" / "g05-094" / "g05-094-00-00.png")
    _image(root / "words" / "g05" / "g05-098" / "g05-098-00-00.png")
    (root / "words.txt").write_text(
        """# comment
g05-094-00-00 ok 154 1 0 0 1 2 Hello
g05-098-00-00 ok 154 1 0 0 1 2 World
g05-099-00-00 ok 154 1 0 0 1 2 Missing
broken line
""",
        encoding="utf-8",
    )
    return root


def test_words_are_parsed_from_the_mirror_layout(tmp_path: Path) -> None:
    root = _tree(tmp_path)
    assert find_words_file(root) == root / "words.txt"
    assert find_words_dir(root, find_words_file(root)) == root / "words"
    rows, skipped = parse_words(root)
    assert [row.text for row in rows] == ["Hello", "World"]
    assert {row.writer for row in rows} == {"154"}
    assert skipped == {"missing_image": 1, "malformed": 1}
    assert rows[0].image.name == "g05-094-00-00.png"


def test_words_convert_to_csv(tmp_path: Path) -> None:
    root = _tree(tmp_path)
    output = tmp_path / "words.csv"
    stats = convert_iam_words(root, output)
    assert stats == {"words": 2, "writers": 1, "missing_image": 1, "malformed": 1}
    with output.open(encoding="utf-8", newline="") as handle:
        rows = list(csv.DictReader(handle))
    assert [row["text"] for row in rows] == ["Hello", "World"]
    assert rows[0]["group"] == "154"
    assert Path(rows[0]["image"]).is_absolute()


def test_words_conversion_validates_input_and_location(tmp_path: Path) -> None:
    root = tmp_path / "empty"
    (root / "words").mkdir(parents=True)
    (root / "words.txt").write_text("# nothing\n", encoding="utf-8")
    with pytest.raises(ValueError, match="no IAM words"):
        convert_iam_words(root, tmp_path / "out.csv")
    with pytest.raises(ValueError, match="inside the repository"):
        convert_iam_words(root, Path(__file__).resolve().parents[2] / "iam_words.csv")
    with pytest.raises(FileNotFoundError):
        convert_iam_words(tmp_path / "missing", tmp_path / "out.csv")
    assert main(["--iam-root", str(tmp_path / "missing"), "--output-csv", str(tmp_path / "o.csv")]) == 2
