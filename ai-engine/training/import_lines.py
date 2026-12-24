"""Import a generic line-level handwriting dataset for CTC training (offline).

Use this for datasets such as IAM Handwriting (English) after converting them to a
simple CSV or JSONL of line crops and exact transcriptions. The `group` column keeps a
writer/source together so the train/validation/test split never leaks one writer across
sides. Output contains customer-provided text (for IAM, public text), so it is refused
inside the repository by default.

CSV (header required)::

    image,text,group
    lines/a01-000u-00.png,A MOVE to stop Mr. Gaitskell from,154

JSONL::

    {"image": "lines/a01-000u-00.png", "text": "...", "group": "154"}

Image paths are resolved relative to the input file. Usage (from `ai-engine/`):

    ..\\.venv\\Scripts\\python.exe training\\import_lines.py ^
        --csv D:\\temp\\iam_lines.csv --output D:\\temp\\handwriting-dataset
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from training.prepare_recognition_dataset import (
    _checked_output,
    _finish_output,
    _normalise_label,
    _open_output,
    split_for,
)

DEFAULT_TRAIN_RATIO = 0.70
DEFAULT_VAL_RATIO = 0.15


@dataclass(frozen=True)
class LineSample:
    image: Path
    text: str
    group: str


def _group_for(image: Path, raw: Any) -> str:
    group = str(raw or "").strip()
    if group:
        return group
    return image.parent.name or "default"


def read_samples(path: str | Path) -> list[LineSample]:
    """Read CSV (header `image,text[,group]`) or JSONL samples."""
    source = Path(path)
    if not source.is_file():
        raise FileNotFoundError(f"line dataset not found: {source}")
    base = source.parent
    rows: list[Any] = []
    if source.suffix.lower() == ".csv":
        with source.open(encoding="utf-8", newline="") as handle:
            reader = csv.DictReader(handle)
            if reader.fieldnames is None or "image" not in reader.fieldnames or "text" not in reader.fieldnames:
                raise ValueError("CSV needs image and text columns")
            rows = list(reader)
    else:
        for number, line in enumerate(
            source.read_text(encoding="utf-8").splitlines(), start=1
        ):
            if not line.strip():
                continue
            try:
                row = json.loads(line)
            except json.JSONDecodeError as exc:
                raise ValueError(f"line {number}: invalid JSON") from exc
            if not isinstance(row, dict):
                raise TypeError(f"line {number}: expected an object")
            rows.append(row)

    samples: list[LineSample] = []
    for row in rows:
        image = str(row.get("image", "")).strip()
        text = _normalise_label(row.get("text"))
        if not image or text is None:
            continue
        path = Path(image)
        if not path.is_absolute():
            path = base / path
        samples.append(LineSample(image=path, text=text, group=_group_for(path, row.get("group"))))
    if not samples:
        raise ValueError("line dataset has no usable image/text rows")
    return samples


def import_lines(
    source: str | Path,
    output_dir: str | Path,
    *,
    train_ratio: float = DEFAULT_TRAIN_RATIO,
    val_ratio: float = DEFAULT_VAL_RATIO,
    allow_inside_repo: bool = False,
) -> dict[str, Any]:
    samples = read_samples(source)
    output = _checked_output(output_dir, allow_inside_repo)
    handles, characters, lines_by_split, skipped = _open_output(output)
    groups = {sample.group for sample in samples}
    groups_used: set[str] = set()
    try:
        for index, sample in enumerate(samples):
            if not sample.image.is_file():
                skipped["missing_image"] = skipped.get("missing_image", 0) + 1
                continue
            try:
                raw = sample.image.read_bytes()
            except OSError:
                skipped["undecodable_image"] = skipped.get("undecodable_image", 0) + 1
                continue
            if not raw:
                skipped["empty_image"] = skipped.get("empty_image", 0) + 1
                continue
            try:
                data = np.frombuffer(raw, dtype=np.uint8)
                gray = cv2.imdecode(data, cv2.IMREAD_GRAYSCALE)
            except cv2.error:
                skipped["undecodable_image"] = skipped.get("undecodable_image", 0) + 1
                continue
            if gray is None or gray.size == 0:
                skipped["undecodable_image"] = skipped.get("undecodable_image", 0) + 1
                continue
            split = split_for(sample.group, train_ratio=train_ratio, val_ratio=val_ratio)
            sample_id = hashlib.sha256(
                f"{sample.group}|{sample.image.as_posix()}|{index}".encode()
            ).hexdigest()[:16]
            relative = Path("lines") / split / f"{sample_id}.png"
            if not cv2.imwrite(str(output / relative), gray):
                skipped["write_failed"] = skipped.get("write_failed", 0) + 1
                continue
            handles[split].write(f"{relative.as_posix()}\t{sample.text}\n")
            lines_by_split[split] += 1
            characters.update(sample.text)
            groups_used.add(sample.group)
    except Exception:
        for handle in handles.values():
            handle.close()
        raise
    return _finish_output(
        output,
        handles,
        characters,
        lines_by_split,
        skipped,
        forms_total=len(groups),
        forms_used=len(groups_used),
        train_ratio=train_ratio,
        val_ratio=val_ratio,
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--csv", type=Path, required=True, help="CSV or JSONL line dataset")
    parser.add_argument("--output", type=Path, required=True, help="dataset directory")
    parser.add_argument("--train-ratio", type=float, default=DEFAULT_TRAIN_RATIO)
    parser.add_argument("--val-ratio", type=float, default=DEFAULT_VAL_RATIO)
    parser.add_argument(
        "--allow-inside-repo",
        action="store_true",
        help="synthetic fixtures only",
    )
    args = parser.parse_args(argv)
    try:
        stats = import_lines(
            args.csv,
            args.output,
            train_ratio=args.train_ratio,
            val_ratio=args.val_ratio,
            allow_inside_repo=args.allow_inside_repo,
        )
    except (OSError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(stats, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
