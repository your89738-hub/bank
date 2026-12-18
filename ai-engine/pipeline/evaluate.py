"""Phase 1.5 evaluation harness (D20, D28).

Reads a JSONL manifest of anonymised form scans with reviewer labels and reports raw
per-field accuracy. It never sets or enforces a pass/fail threshold: D28 says the
threshold is recorded in ARCHITECTURE.md only after the 200-form corpus has been
measured, so this report is descriptive only.

Manifest line shape::

    {"image": "forms/001.png",
     "labels": {
       "date_of_birth": "1990-04-12",
       "form_date": "2026-12-17",
       "currency": "MMK",
       "account_type": "Savings"
     }}

Paths are resolved relative to the manifest file. Fields are scored generically from the
template kinds: `date_digits`, `digit_cells`, `integer_digits` (including the NRC groups
present only on the provisional template) and every `checkbox_group`. A label may give
`nrc_number` instead of `nrc_township` / `nrc_serial` on the provisional template.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from pipeline.digits import DigitClassifier
from pipeline.extract import extract_form
from pipeline.template import FieldDef, FormTemplate, load_template

NRC_GROUPS_PATTERN = re.compile(
    r"^(\d{1,2})/[^\s/()]{1,12}\([^\s/()]{1,4}\)(\d{6})$"
)
DATE_FORMATS = ("%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y")

Extractor = Callable[..., Any]


DATE_KINDS = frozenset({"date_digits"})
DIGIT_KINDS = frozenset({"digit_cells", "date_digits", "integer_digits"})
NRC_GROUP_FIELDS = {"nrc_township": "township", "nrc_serial": "serial"}


def _normalise_truth(field: FieldDef, value: Any) -> Any:
    if value is None:
        return None
    if field.kind in DATE_KINDS:
        if isinstance(value, str):
            text = value.strip()
            for fmt in DATE_FORMATS:
                try:
                    parsed = datetime.strptime(text, fmt).date()
                    return parsed.isoformat()
                except ValueError:
                    continue
            return text
        return str(value)
    if field.kind == "digit_cells":
        return "".join(ch for ch in str(value) if ch.isdigit())
    if field.kind == "integer_digits":
        if isinstance(value, bool):
            return value
        if isinstance(value, int):
            return value
        if isinstance(value, float) and value.is_integer():
            return int(value)
        text = "".join(ch for ch in str(value) if ch.isdigit())
        return int(text) if text else None
    if field.kind == "checkbox_group":
        return str(value).strip()
    return value


def _truth_groups(labels: dict[str, Any], template: FormTemplate) -> dict[str, Any]:
    groups: dict[str, Any] = {}
    for name in NRC_GROUP_FIELDS:
        field = template.fields.get(name)
        if field is not None and name in labels:
            groups[name] = _normalise_truth(field, labels[name])
    if ("nrc_township" not in groups or "nrc_serial" not in groups) and labels.get(
        "nrc_number"
    ):
        match = NRC_GROUPS_PATTERN.match(str(labels["nrc_number"]).strip())
        if match:
            if "nrc_township" in template.fields:
                groups.setdefault("nrc_township", match.group(1))
            if "nrc_serial" in template.fields:
                groups.setdefault("nrc_serial", match.group(2))
    return groups


def _rate(correct: int, labelled: int) -> float | None:
    if labelled == 0:
        return None
    return round(correct / labelled, 4)


def evaluate_records(
    records: list[tuple[Path, dict[str, Any]]],
    *,
    template: FormTemplate | None = None,
    classifier: DigitClassifier | None = None,
    extractor: Extractor = extract_form,
) -> dict[str, Any]:
    """Run extraction over `(image_path, labels)` pairs and aggregate raw accuracies."""
    resolved_template = template or load_template()
    if classifier is None:
        classifier = DigitClassifier()

    digit_fields = [
        name
        for name, field in resolved_template.fields.items()
        if field.kind in DIGIT_KINDS
    ]
    checkbox_fields = [
        name
        for name, field in resolved_template.fields.items()
        if field.kind == "checkbox_group"
    ]
    digit_counts = {name: {"labelled": 0, "correct": 0} for name in digit_fields}
    checkbox_counts = {
        name: {"labelled": 0, "correct": 0} for name in checkbox_fields
    }
    confusions: dict[str, dict[str, dict[str, int]]] = {
        name: {} for name in checkbox_fields
    }
    detection = {
        "total": 0,
        "detected": 0,
        "confidences": [],
        "methods": {"quad": 0, "ink_bbox": 0, "full_frame": 0},
    }
    errors: list[dict[str, str]] = []
    timings: list[float] = []

    for image_path, labels in records:
        detection["total"] += 1
        try:
            result = extractor(image_path, template=resolved_template, classifier=classifier)
            payload = result.to_dict()
        except Exception as exc:  # noqa: BLE001 - report extraction failure per form
            errors.append({"image": str(image_path), "error": str(exc)})
            continue

        image_info = payload["image"]
        page = image_info["page"]
        method = str(page.get("method", "full_frame"))
        detection["methods"][method] = detection["methods"].get(method, 0) + 1
        if method in {"quad", "ink_bbox"}:
            detection["detected"] += 1
        detection["confidences"].append(float(page.get("confidence", 0.0)))
        timings.append(float(payload["timings_ms"]["total"]))

        truth_groups = _truth_groups(labels, resolved_template)
        for name in digit_fields:
            field = resolved_template.fields[name]
            if name in NRC_GROUP_FIELDS:
                if name not in truth_groups:
                    continue
                expected = truth_groups[name]
                predicted = payload.get("nrc_digits", {}).get(NRC_GROUP_FIELDS[name])
            else:
                if name not in labels:
                    continue
                expected = _normalise_truth(field, labels.get(name))
                predicted = payload["fields"].get(name)
            digit_counts[name]["labelled"] += 1
            if predicted == expected:
                digit_counts[name]["correct"] += 1

        for name in checkbox_fields:
            if name not in labels:
                continue
            expected = _normalise_truth(resolved_template.fields[name], labels[name])
            predicted = payload["fields"].get(name)
            expected_key = "__none__" if expected is None else str(expected)
            predicted_key = "__none__" if predicted is None else str(predicted)
            checkbox_counts[name]["labelled"] += 1
            if predicted_key == expected_key:
                checkbox_counts[name]["correct"] += 1
            row = confusions[name].setdefault(expected_key, {})
            row[predicted_key] = row.get(predicted_key, 0) + 1

    confidences = detection.pop("confidences")
    detection["rate"] = _rate(detection["detected"], detection["total"])
    detection["mean_confidence"] = (
        round(sum(confidences) / len(confidences), 4) if confidences else None
    )

    digits_report = {
        name: {
            "labelled": counts["labelled"],
            "correct": counts["correct"],
            "accuracy": _rate(counts["correct"], counts["labelled"]),
        }
        for name, counts in digit_counts.items()
    }
    checkbox_report = {
        name: {
            "labelled": checkbox_counts[name]["labelled"],
            "correct": checkbox_counts[name]["correct"],
            "accuracy": _rate(
                checkbox_counts[name]["correct"], checkbox_counts[name]["labelled"]
            ),
            "confusion": confusions[name],
        }
        for name in checkbox_fields
    }
    manual_fields = [
        name
        for name, field in resolved_template.fields.items()
        if field.kind == "manual"
    ]
    if "branch" not in manual_fields:
        manual_fields.append("branch")
    return {
        "generated_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "template_version": resolved_template.version,
        "template_id": resolved_template.template_id,
        "total_forms": len(records),
        "extraction_errors": errors,
        "field_box_detection": detection,
        "digits": digits_report,
        "checkbox_vocabulary": checkbox_report,
        "manual_fields_not_scored": manual_fields,
        "performance": {
            "mean_total_ms": round(sum(timings) / len(timings), 2) if timings else None,
            "forms_timed": len(timings),
        },
        "threshold_applied": False,
        "note": (
            "Raw per-field accuracy only (D28). No numeric threshold is recorded until the "
            "200-form corpus (D20) has been measured."
        ),
    }


def load_manifest(manifest_path: str | Path) -> list[tuple[Path, dict[str, Any]]]:
    source = Path(manifest_path)
    if not source.is_file():
        raise FileNotFoundError(f"manifest not found: {source}")
    base = source.parent
    records: list[tuple[Path, dict[str, Any]]] = []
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
        records.append((image, labels))
    return records


def evaluate_manifest(
    manifest_path: str | Path,
    *,
    template: FormTemplate | str | Path | None = None,
    classifier: DigitClassifier | None = None,
    extractor: Extractor = extract_form,
) -> dict[str, Any]:
    resolved_template = template if isinstance(template, FormTemplate) else load_template(template)
    records = load_manifest(manifest_path)
    return evaluate_records(
        records,
        template=resolved_template,
        classifier=classifier,
        extractor=extractor,
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Report raw per-field extraction accuracy for a labelled form manifest."
    )
    parser.add_argument("--manifest", type=Path, required=True, help="JSONL manifest path")
    parser.add_argument("--template", type=Path, default=None, help="template JSON override")
    parser.add_argument("--output", type=Path, default=None, help="write the JSON report here")
    args = parser.parse_args(argv)
    try:
        report = evaluate_manifest(args.manifest, template=args.template)
    except (OSError, TypeError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    text = json.dumps(report, indent=2, ensure_ascii=False)
    if args.output is not None:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(text + "\n", encoding="utf-8")
    print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
