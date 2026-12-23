"""Prepare labelled handwriting line crops for offline training (D18/D51).

Reads a JSONL manifest of form images with reviewer labels (the same shape as
`pipeline/evaluate.py`), aligns each page with the local template, isolates added
handwriting against the blank reference and writes inference-consistent line PNGs plus
PaddleOCR-style label files and a character dictionary.

The output contains customer text when real forms are used. It is refused inside the
repository by default; write it to a temporary/encrypted location outside the repo and
delete it after training. The D17/D20 evaluation corpus must never be used here.

Usage (from `ai-engine/`):

    ..\\.venv\\Scripts\\python.exe training\\prepare_recognition_dataset.py \\
        --manifest path\\to\\manifest.jsonl --output D:\\temp\\handwriting-dataset
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
import zipfile
from pathlib import Path
from typing import Any

import cv2
import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from pipeline.handwriting import HANDWRITING_FIELDS, prepare_line_image
from pipeline.preprocess import preprocess_image
from pipeline.template import FormTemplate, load_template

REPO_ROOT = ROOT.parent
SPLITS = ("train", "val", "test")
MAX_LABEL_LENGTH = 300
DEFAULT_TRAIN_RATIO = 0.70
DEFAULT_VAL_RATIO = 0.15


def load_manifest(manifest_path: str | Path) -> list[tuple[Path, Path, dict[str, Any]]]:
    """Return `(manifest_dir, image_path, labels)` rows, resolving relative images."""
    source = Path(manifest_path)
    if not source.is_file():
        raise FileNotFoundError(f"manifest not found: {source}")
    base = source.parent
    records: list[tuple[Path, Path, dict[str, Any]]] = []
    for line_number, line in enumerate(
        source.read_text(encoding="utf-8").splitlines(), start=1
    ):
        stripped = line.strip()
        if not stripped:
            continue
        try:
            row = json.loads(stripped)
        except json.JSONDecodeError as exc:
            raise ValueError(f"manifest line {line_number}: invalid JSON ({exc})") from exc
        if not isinstance(row, dict) or "image" not in row:
            raise ValueError(f"manifest line {line_number}: missing 'image'")
        labels = row.get("labels", {})
        if not isinstance(labels, dict):
            raise TypeError(f"manifest line {line_number}: 'labels' must be an object")
        image = Path(str(row["image"]))
        if not image.is_absolute():
            image = base / image
        records.append((base, image, labels))
    return records


def split_for(
    key: str,
    *,
    train_ratio: float = DEFAULT_TRAIN_RATIO,
    val_ratio: float = DEFAULT_VAL_RATIO,
) -> str:
    """Deterministic form-grouped split from a stable key (no cross-split leakage)."""
    if not 0.0 < train_ratio < 1.0 or val_ratio < 0.0:
        raise ValueError("split ratios are invalid")
    if train_ratio + val_ratio >= 1.0:
        raise ValueError("train and val ratios must leave a test share")
    bucket = int(hashlib.sha256(key.encode("utf-8")).hexdigest(), 16) % 10_000
    share = bucket / 10_000
    if share < train_ratio:
        return "train"
    if share < train_ratio + val_ratio:
        return "val"
    return "test"


def _sample_id(image_key: str, field: str) -> str:
    digest = hashlib.sha256(f"{image_key}|{field}".encode()).hexdigest()
    return digest[:16]


def _normalise_label(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    text = " ".join(value.split()).strip()
    if not text or len(text) > MAX_LABEL_LENGTH:
        return None
    return text


def _reference_gray(template: FormTemplate) -> np.ndarray | None:
    if template.reference_image is None:
        return None
    try:
        with Image.open(template.reference_image) as image:
            return np.asarray(image.convert("L"), dtype=np.uint8)
    except (OSError, ValueError):
        return None


def _checked_output(output_dir: str | Path, allow_inside_repo: bool) -> Path:
    output = Path(output_dir).resolve()
    if not allow_inside_repo:
        try:
            output.relative_to(REPO_ROOT.resolve())
        except ValueError:
            pass
        else:
            raise ValueError(
                "refusing to write labelled data inside the repository; choose a "
                "temporary directory outside it (or pass --allow-inside-repo for "
                "synthetic fixtures only)"
            )
    return output


def _open_output(
    output: Path,
) -> tuple[dict[str, Any], set[str], dict[str, int], dict[str, int]]:
    for split in SPLITS:
        (output / "lines" / split).mkdir(parents=True, exist_ok=True)
    handles = {
        split: (output / f"rec_gt_{split}.txt").open("w", encoding="utf-8")
        for split in SPLITS
    }
    return (
        handles,
        set(),
        {split: 0 for split in SPLITS},
        {},
    )


def _finish_output(
    output: Path,
    handles: dict[str, Any],
    characters: set[str],
    lines_by_split: dict[str, int],
    skipped: dict[str, int],
    *,
    forms_total: int,
    forms_used: int,
    train_ratio: float,
    val_ratio: float,
) -> dict[str, Any]:
    for handle in handles.values():
        handle.close()
    dictionary = sorted(character for character in characters if not character.isspace())
    (output / "my_dict.txt").write_text(
        "".join(f"{character}\n" for character in dictionary), encoding="utf-8"
    )
    stats = {
        "manifest_forms": forms_total,
        "forms_used": forms_used,
        "lines_by_split": lines_by_split,
        "lines_total": sum(lines_by_split.values()),
        "characters": len(dictionary),
        "skipped": dict(sorted(skipped.items())),
        "train_ratio": train_ratio,
        "val_ratio": val_ratio,
        "note": (
            "Counts only. The output directory holds customer text; keep it outside "
            "the repository, protect it and delete it after training."
        ),
    }
    (output / "dataset_stats.json").write_text(
        json.dumps(stats, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    return stats


def prepare_dataset(
    manifest_path: str | Path,
    output_dir: str | Path,
    *,
    template: FormTemplate | None = None,
    train_ratio: float = DEFAULT_TRAIN_RATIO,
    val_ratio: float = DEFAULT_VAL_RATIO,
    allow_inside_repo: bool = False,
) -> dict[str, Any]:
    """Write line crops, label files, a character dict and count-only statistics."""
    output = _checked_output(output_dir, allow_inside_repo)
    resolved_template = template or load_template()
    reference = _reference_gray(resolved_template)
    records = load_manifest(manifest_path)
    handles, characters, lines_by_split, skipped = _open_output(output)
    forms_used = 0

    def skip(reason: str) -> None:
        skipped[reason] = skipped.get(reason, 0) + 1

    try:
        for _, image_path, labels in records:
            image_key = str(image_path)
            if not image_path.is_file():
                skip("missing_image")
                continue
            try:
                page = preprocess_image(image_path, resolved_template)
            except Exception as exc:  # noqa: BLE001 - count the class name only
                skip(f"preprocess_{type(exc).__name__}")
                continue
            if page.warnings:
                skip("page_unreliable")
                continue
            canonical = page.canonical
            split = split_for(
                image_key, train_ratio=train_ratio, val_ratio=val_ratio
            )
            wrote_form = False
            for field in HANDWRITING_FIELDS:
                label = _normalise_label(labels.get(field))
                if label is None:
                    continue
                definition = resolved_template.fields.get(field)
                if definition is None or definition.box is None:
                    skip("field_not_in_template")
                    continue
                box = definition.box
                roi = canonical[
                    max(0, box.y) : max(0, box.y2), max(0, box.x) : max(0, box.x2)
                ]
                if roi.size == 0:
                    skip("empty_roi")
                    continue
                reference_roi = None
                if reference is not None and reference.shape == canonical.shape:
                    reference_roi = reference[
                        max(0, box.y) : max(0, box.y2),
                        max(0, box.x) : max(0, box.x2),
                    ]
                strip, _ink = prepare_line_image(roi, reference_roi)
                if strip is None:
                    skip("no_ink")
                    continue
                sample_id = _sample_id(image_key, field)
                relative = Path("lines") / split / f"{sample_id}.png"
                target = output / relative
                if not cv2.imwrite(str(target), strip):
                    skip("write_failed")
                    continue
                handles[split].write(f"{relative.as_posix()}\t{label}\n")
                lines_by_split[split] += 1
                characters.update(label)
                wrote_form = True
            if wrote_form:
                forms_used += 1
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
        forms_total=len(records),
        forms_used=forms_used,
        train_ratio=train_ratio,
        val_ratio=val_ratio,
    )


def prepare_from_pool_export(
    export_zip: str | Path,
    output_dir: str | Path,
    *,
    template: FormTemplate | None = None,
    train_ratio: float = DEFAULT_TRAIN_RATIO,
    val_ratio: float = DEFAULT_VAL_RATIO,
    allow_inside_repo: bool = False,
) -> dict[str, Any]:
    """Build a recognition dataset from an administrator-approved D50 export ZIP.

    Only handwriting samples are used; digit/checkbox samples belong to other models.
    Splitting groups by form ID so one form never appears on both sides. The raw crop is
    cleaned against the blank template reference exactly like runtime inference.
    """
    output = _checked_output(output_dir, allow_inside_repo)
    resolved_template = template or load_template()
    reference = _reference_gray(resolved_template)
    handles, characters, lines_by_split, skipped = _open_output(output)
    forms: set[str] = set()
    forms_used: set[str] = set()
    total_rows = 0
    try:
        with zipfile.ZipFile(export_zip) as archive:
            names = set(archive.namelist())
            if "manifest.jsonl" not in names:
                raise ValueError("training export has no manifest.jsonl")
            for line in archive.read("manifest.jsonl").decode("utf-8").splitlines():
                if not line.strip():
                    continue
                total_rows += 1
                item = json.loads(line)
                if item.get("kind") != "handwriting":
                    skipped["not_handwriting"] = skipped.get("not_handwriting", 0) + 1
                    continue
                label = _normalise_label(item.get("label"))
                crop_name = str(item.get("crop", ""))
                form_id = str(item.get("form_id", "")).strip()
                field = str(item.get("field", "")).strip()
                if label is None or crop_name not in names or not form_id or not field:
                    skipped["invalid_manifest_row"] = (
                        skipped.get("invalid_manifest_row", 0) + 1
                    )
                    continue
                forms.add(form_id)
                raw = np.frombuffer(archive.read(crop_name), dtype=np.uint8)
                gray = cv2.imdecode(raw, cv2.IMREAD_GRAYSCALE)
                if gray is None or gray.size == 0:
                    skipped["undecodable_crop"] = skipped.get("undecodable_crop", 0) + 1
                    continue
                reference_roi = None
                definition = resolved_template.fields.get(field)
                if (
                    reference is not None
                    and definition is not None
                    and definition.box is not None
                    and reference.shape == (resolved_template.height, resolved_template.width)
                ):
                    box = definition.box
                    reference_roi = reference[
                        max(0, box.y) : max(0, box.y2),
                        max(0, box.x) : max(0, box.x2),
                    ]
                    if reference_roi.shape != gray.shape:
                        reference_roi = None
                strip, _ink = prepare_line_image(gray, reference_roi)
                if strip is None:
                    skipped["no_ink"] = skipped.get("no_ink", 0) + 1
                    continue
                split = split_for(form_id, train_ratio=train_ratio, val_ratio=val_ratio)
                sample_id = _sample_id(form_id + "|" + crop_name, field)
                relative = Path("lines") / split / f"{sample_id}.png"
                if not cv2.imwrite(str(output / relative), strip):
                    skipped["write_failed"] = skipped.get("write_failed", 0) + 1
                    continue
                handles[split].write(f"{relative.as_posix()}\t{label}\n")
                lines_by_split[split] += 1
                characters.update(label)
                forms_used.add(form_id)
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
        forms_total=len(forms),
        forms_used=len(forms_used),
        train_ratio=train_ratio,
        val_ratio=val_ratio,
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--manifest", type=Path, help="JSONL form/label manifest")
    source.add_argument(
        "--pool-export", type=Path, help="administrator-approved D50 export ZIP"
    )
    parser.add_argument("--output", type=Path, required=True, help="dataset directory")
    parser.add_argument("--template", type=Path, default=None, help="template JSON")
    parser.add_argument("--train-ratio", type=float, default=DEFAULT_TRAIN_RATIO)
    parser.add_argument("--val-ratio", type=float, default=DEFAULT_VAL_RATIO)
    parser.add_argument(
        "--allow-inside-repo",
        action="store_true",
        help="only for synthetic fixtures; real labels must stay outside the repo",
    )
    args = parser.parse_args(argv)
    try:
        template = load_template(args.template)
        if args.pool_export is not None:
            stats = prepare_from_pool_export(
                args.pool_export,
                args.output,
                template=template,
                train_ratio=args.train_ratio,
                val_ratio=args.val_ratio,
                allow_inside_repo=args.allow_inside_repo,
            )
        else:
            stats = prepare_dataset(
                args.manifest,
                args.output,
                template=template,
                train_ratio=args.train_ratio,
                val_ratio=args.val_ratio,
                allow_inside_repo=args.allow_inside_repo,
            )
    except (OSError, TypeError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(stats, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
