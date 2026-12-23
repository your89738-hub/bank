"""Import a Roboflow YOLO export as a handwriting recognition dataset (offline, D18/D51).

Roboflow is used here only as an annotation/dataset tool; the runtime stays local
(D54). A YOLO export carries boxes and class IDs, not arbitrary Myanmar transcriptions,
so text comes from one of:

- `--transcriptions manifest.jsonl`: `{"image": "...", "labels": {"full_name": "..."}}`
  (same shape as `pipeline/evaluate.py`), matched by path relative to the export root or
  by file name; or
- `--class-as-label`: use the class name itself as the text (only for a small fixed
  vocabulary such as relationship values).

Class names must be canonical field names (`full_name`, `address`, ...) for a box to be
used; other classes are counted and skipped. Splits can keep Roboflow's train/valid/test
or be regrouped by form so one form never appears on both sides.

The output contains customer text: it is refused inside the repository by default.

Usage (from `ai-engine/`):

    python training/import_roboflow_yolo.py --export D:\\temp\\roboflow-export \\
        --transcriptions D:\\temp\\manifest.jsonl --output D:\\temp\\handwriting
"""

from __future__ import annotations

import argparse
import ast
import hashlib
import json
import re
import sys
from pathlib import Path
from typing import Any

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from pipeline.handwriting import HANDWRITING_FIELDS, prepare_line_image
from pipeline.template import FormTemplate, load_template
from training.prepare_recognition_dataset import (
    _checked_output,
    _finish_output,
    _normalise_label,
    _open_output,
    _reference_gray,
    split_for,
)

SPLIT_ALIASES = {"train": "train", "valid": "val", "val": "val", "test": "test"}
DEFAULT_FORM_PATTERN = r"^([^_\\-]+)"


class RoboflowExportError(ValueError):
    """The Roboflow export is missing files or is malformed."""


def _read_yaml(path: Path) -> dict[str, Any]:
    text = path.read_text(encoding="utf-8")
    try:
        import yaml

        data = yaml.safe_load(text)
        if isinstance(data, dict):
            return data
    except Exception:  # noqa: BLE001 - fall back to the tiny parser below
        data = {}
    data = data if isinstance(data, dict) else {}
    data: dict[str, Any]
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or ":" not in stripped:
            continue
        key, _, value = stripped.partition(":")
        value = value.strip()
        if value.startswith("[") and value.endswith("]"):
            try:
                data[key.strip()] = ast.literal_eval(value)
            except (ValueError, SyntaxError):
                data[key.strip()] = value
        else:
            data[key.strip()] = value
    return data


def read_yolo_export(export_dir: str | Path) -> dict[str, Any]:
    """Return `{names, splits}` from a Roboflow YOLO export directory."""
    root = Path(export_dir)
    data_file = root / "data.yaml"
    if not data_file.is_file():
        raise RoboflowExportError(f"data.yaml not found in {root}")
    data = _read_yaml(data_file)
    names = data.get("names")
    if isinstance(names, dict):
        try:
            names = [names[index] for index in range(len(names))]
        except KeyError as exc:
            raise RoboflowExportError("data.yaml names map is incomplete") from exc
    if not isinstance(names, list) or not names:
        raise RoboflowExportError("data.yaml has no class names")
    names = [str(item) for item in names]
    splits: dict[str, Path] = {}
    for key, value in data.items():
        if key not in SPLIT_ALIASES or not isinstance(value, str) or not value.strip():
            continue
        images_dir = (root / value.strip()).resolve()
        if not images_dir.is_dir():
            continue
        splits[SPLIT_ALIASES[key]] = images_dir
    if not splits:
        raise RoboflowExportError("data.yaml defines no usable train/valid/test image paths")
    return {"root": root, "names": names, "splits": splits}


def load_transcriptions(path: str | Path | None, root: Path) -> tuple[dict[str, dict], dict[str, dict]]:
    """Index a JSONL manifest by relative path and by file name."""
    by_path: dict[str, dict] = {}
    by_name: dict[str, dict] = {}
    if path is None:
        return by_path, by_name
    source = Path(path)
    if not source.is_file():
        raise RoboflowExportError(f"transcription manifest not found: {source}")
    for line_number, line in enumerate(
        source.read_text(encoding="utf-8").splitlines(), start=1
    ):
        if not line.strip():
            continue
        try:
            row = json.loads(line)
        except json.JSONDecodeError as exc:
            raise RoboflowExportError(
                f"transcription line {line_number}: invalid JSON"
            ) from exc
        if not isinstance(row, dict) or not isinstance(row.get("labels"), dict):
            raise RoboflowExportError(
                f"transcription line {line_number}: expected image and labels"
            )
        image = str(row.get("image", "")).strip()
        if not image:
            raise RoboflowExportError(
                f"transcription line {line_number}: missing image"
            )
        labels = {
            str(key): str(value)
            for key, value in row["labels"].items()
            if isinstance(value, str) and value.strip()
        }
        resolved = Path(image)
        if not resolved.is_absolute():
            resolved = (root / resolved).resolve()
        try:
            key = resolved.relative_to(root.resolve()).as_posix()
        except ValueError:
            key = Path(image).as_posix()
        by_path[key] = labels
        by_name[Path(image).name] = labels
    return by_path, by_name


def _labels_for(
    image_path: Path,
    root: Path,
    by_path: dict[str, dict],
    by_name: dict[str, dict],
) -> dict:
    try:
        key = image_path.resolve().relative_to(root.resolve()).as_posix()
    except ValueError:
        key = image_path.as_posix()
    return by_path.get(key) or by_name.get(image_path.name) or {}


def _yolo_boxes(label_path: Path, width: int, height: int) -> list[tuple[int, tuple[int, int, int, int]]]:
    boxes: list[tuple[int, tuple[int, int, int, int]]] = []
    if not label_path.is_file():
        return boxes
    for line_number, line in enumerate(
        label_path.read_text(encoding="utf-8").splitlines(), start=1
    ):
        parts = line.split()
        if not parts:
            continue
        if len(parts) != 5:
            raise RoboflowExportError(f"{label_path.name} line {line_number}: expected 5 values")
        try:
            class_id = int(parts[0])
            x_center, y_center, box_w, box_h = (float(value) for value in parts[1:])
        except ValueError as exc:
            raise RoboflowExportError(
                f"{label_path.name} line {line_number}: non-numeric YOLO box"
            ) from exc
        if not (0 <= x_center <= 1 and 0 <= y_center <= 1 and box_w > 0 and box_h > 0):
            continue
        x0 = max(0, round((x_center - box_w / 2) * width))
        y0 = max(0, round((y_center - box_h / 2) * height))
        x1 = min(width, round((x_center + box_w / 2) * width))
        y1 = min(height, round((y_center + box_h / 2) * height))
        if x1 > x0 and y1 > y0:
            boxes.append((class_id, (x0, y0, x1, y1)))
    return boxes


def _sample_id(image_key: str, field: str, index: int) -> str:
    return hashlib.sha256(f"{image_key}|{field}|{index}".encode()).hexdigest()[:16]


def import_export(
    export_dir: str | Path,
    output_dir: str | Path,
    *,
    transcriptions: str | Path | None = None,
    class_as_label: bool = False,
    template: FormTemplate | None = None,
    regroup: bool = False,
    form_pattern: str = DEFAULT_FORM_PATTERN,
    train_ratio: float = 0.70,
    val_ratio: float = 0.15,
    allow_inside_repo: bool = False,
) -> dict[str, Any]:
    if transcriptions is None and not class_as_label:
        raise RoboflowExportError(
            "a YOLO export has no text labels: pass --transcriptions or --class-as-label"
        )
    export = read_yolo_export(export_dir)
    root: Path = export["root"]
    names: list[str] = export["names"]
    resolved_template = template or load_template()
    reference = _reference_gray(resolved_template)
    by_path, by_name = load_transcriptions(transcriptions, root)
    output = _checked_output(output_dir, allow_inside_repo)
    handles, characters, lines_by_split, skipped = _open_output(output)
    try:
        pattern = re.compile(form_pattern)
    except re.error as exc:
        raise RoboflowExportError(f"invalid --form-pattern: {exc}") from exc
    images_seen = 0
    groups: set[str] = set()
    groups_used: set[str] = set()

    def skip(reason: str) -> None:
        skipped[reason] = skipped.get(reason, 0) + 1

    try:
        for split_name, images_dir in export["splits"].items():
            labels_dir = images_dir.parent / "labels"
            for image_path in sorted(images_dir.iterdir()):
                if not image_path.is_file():
                    continue
                images_seen += 1
                gray = cv2.imdecode(
                    np.frombuffer(image_path.read_bytes(), dtype=np.uint8),
                    cv2.IMREAD_GRAYSCALE,
                )
                if gray is None or gray.size == 0:
                    skip("undecodable_image")
                    continue
                height, width = gray.shape
                boxes = _yolo_boxes(labels_dir / f"{image_path.stem}.txt", width, height)
                if not boxes:
                    skip("no_boxes")
                    continue
                labels = _labels_for(image_path, root, by_path, by_name)
                image_key = image_path.relative_to(root).as_posix()
                match = pattern.match(image_path.stem)
                form_key = match.group(1) if match and match.groups() else image_path.stem
                groups.add(form_key)
                for index, (class_id, (x0, y0, x1, y1)) in enumerate(boxes):
                    if class_id < 0 or class_id >= len(names):
                        skip("unknown_class")
                        continue
                    field = names[class_id]
                    if field not in HANDWRITING_FIELDS:
                        skip("non_handwriting_class")
                        continue
                    raw_label = labels.get(field) or (field if class_as_label else None)
                    label = _normalise_label(raw_label)
                    if label is None:
                        skip("no_transcription")
                        continue
                    roi = gray[y0:y1, x0:x1]
                    reference_roi = None
                    if (
                        reference is not None
                        and reference.shape == gray.shape
                        and y1 <= reference.shape[0]
                        and x1 <= reference.shape[1]
                    ):
                        reference_roi = reference[y0:y1, x0:x1]
                    strip, _ink = prepare_line_image(roi, reference_roi)
                    if strip is None:
                        skip("no_ink")
                        continue
                    split = (
                        split_for(form_key, train_ratio=train_ratio, val_ratio=val_ratio)
                        if regroup
                        else split_name
                    )
                    relative = (
                        Path("lines") / split / f"{_sample_id(image_key, field, index)}.png"
                    )
                    if not cv2.imwrite(str(output / relative), strip):
                        skip("write_failed")
                        continue
                    handles[split].write(f"{relative.as_posix()}\t{label}\n")
                    lines_by_split[split] += 1
                    characters.update(label)
                    groups_used.add(form_key)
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
    parser.add_argument("--export", type=Path, required=True, help="Roboflow YOLO export")
    parser.add_argument("--output", type=Path, required=True, help="dataset directory")
    parser.add_argument("--transcriptions", type=Path, default=None, help="JSONL manifest")
    parser.add_argument(
        "--class-as-label",
        action="store_true",
        help="use the YOLO class name as text (small fixed vocabulary only)",
    )
    parser.add_argument("--template", type=Path, default=None, help="template JSON")
    parser.add_argument(
        "--regroup",
        action="store_true",
        help="ignore Roboflow splits and split by form instead (avoids leakage)",
    )
    parser.add_argument("--form-pattern", default=DEFAULT_FORM_PATTERN)
    parser.add_argument("--train-ratio", type=float, default=0.70)
    parser.add_argument("--val-ratio", type=float, default=0.15)
    parser.add_argument(
        "--allow-inside-repo",
        action="store_true",
        help="synthetic fixtures only",
    )
    args = parser.parse_args(argv)
    try:
        stats = import_export(
            args.export,
            args.output,
            transcriptions=args.transcriptions,
            class_as_label=args.class_as_label,
            template=load_template(args.template),
            regroup=args.regroup,
            form_pattern=args.form_pattern,
            train_ratio=args.train_ratio,
            val_ratio=args.val_ratio,
            allow_inside_repo=args.allow_inside_repo,
        )
    except (OSError, RoboflowExportError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(stats, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
