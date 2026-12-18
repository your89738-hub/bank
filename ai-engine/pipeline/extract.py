"""Orchestration: preprocess a form, read allowed fields and assemble the D48/D51 shape."""

from __future__ import annotations

import time
from dataclasses import dataclass
from datetime import date
from functools import lru_cache
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image

from pipeline.checkbox import read_checkbox_group
from pipeline.digits import (
    DigitClassifier,
    DigitFieldReading,
    read_digit_field,
)
from pipeline.handwriting import (
    HANDWRITING_FIELDS,
    MIN_SUGGESTION_CONFIDENCE,
    HandwritingRecognizer,
    active_recognizer,
    read_handwriting_field,
)
from pipeline.preprocess import preprocess_image
from pipeline.template import Box, FieldDef, FormTemplate, load_template

ENGINE_VERSION = "openflow-ai-0.7.0"

# Page-level warnings that mean the canonical warp cannot be trusted: machine
# values are withheld (evidence is still recorded for diagnostics) under D46.
_UNRELIABLE_PAGE_WARNINGS = frozenset(
    {
        "page_frame_not_detected",
        "page_orientation_suspect",
        "page_orientation_unverified",
    }
)

# All 45 §6.1 keys (D10, extended by D48). The template decides which fields exist
# and which kind each one is; the output always carries the full contract.
FIELD_ORDER = (
    "full_name",
    "nrc_number",
    "date_of_birth",
    "phone_number",
    "address",
    "branch",
    "account_type",
    "initial_deposit",
    "form_date",
    "currency",
    "product_name",
    "account_type_2",
    "account_type_3",
    "father_name",
    "gender",
    "marital_status",
    "nationality",
    "email",
    "passport_number",
    "passport_expiry_place",
    "visa_expiry_date",
    "education",
    "permanent_address",
    "occupation",
    "sector",
    "company_name",
    "designation",
    "source_of_income",
    "estimated_annual_income",
    "minor_name",
    "minor_nrc",
    "minor_date_of_birth",
    "minor_relationship",
    "nominee_name",
    "nominee_account_number",
    "nominee_nrc",
    "nominee_mobile",
    "nominee_address",
    "nominee_relationship",
    "introducer_name",
    "introducer_nrc",
    "introducer_account_number",
    "introducer_2_name",
    "introducer_2_nrc",
    "introducer_2_account_number",
)

_NRC_GROUPS = {
    "nrc_township": "township",
    "nrc_serial": "serial",
}


@dataclass
class ExtractionResult:
    fields: dict[str, Any]
    confidence: dict[str, float | None]
    nrc_digits: dict[str, str | None]
    template_id: str
    template_version: str
    engine_version: str
    warnings: list[str]
    image: dict[str, Any]
    field_boxes: dict[str, Any]
    evidence: dict[str, Any]
    timings_ms: dict[str, float]

    def to_dict(self) -> dict[str, Any]:
        return {
            "engine_version": self.engine_version,
            "template_id": self.template_id,
            "template_version": self.template_version,
            "fields": self.fields,
            "confidence": self.confidence,
            "nrc_digits": self.nrc_digits,
            "warnings": self.warnings,
            "image": self.image,
            "field_boxes": self.field_boxes,
            "evidence": self.evidence,
            "timings_ms": self.timings_ms,
        }


@lru_cache(maxsize=1)
def _default_template() -> FormTemplate:
    return load_template()


@lru_cache(maxsize=1)
def _default_classifier() -> DigitClassifier:
    return DigitClassifier()


@lru_cache(maxsize=1)
def _default_handwriting() -> HandwritingRecognizer:
    return active_recognizer()


@lru_cache(maxsize=4)
def _load_reference_gray(path_str: str) -> np.ndarray | None:
    try:
        with Image.open(path_str) as image:
            return np.asarray(image.convert("L"), dtype=np.uint8)
    except (OSError, ValueError):
        return None


def _template_reference(template: FormTemplate) -> np.ndarray | None:
    if template.reference_image is None:
        return None
    return _load_reference_gray(str(template.reference_image))


def _resolve_template(template: FormTemplate | str | Path | None) -> FormTemplate:
    if template is None:
        return _default_template()
    if isinstance(template, FormTemplate):
        return template
    return load_template(template)


def _union_box(cells: tuple[Box, ...]) -> Box:
    x0 = min(cell.x for cell in cells)
    y0 = min(cell.y for cell in cells)
    x1 = max(cell.x2 for cell in cells)
    y1 = max(cell.y2 for cell in cells)
    return Box(x=x0, y=y0, width=x1 - x0, height=y1 - y0)


def _field_boxes(template: FormTemplate) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for name, field in template.fields.items():
        if field.kind == "manual" and field.box is not None:
            result[name] = {"kind": field.kind, "box": field.box.as_dict()}
        elif field.kind in {"digit_cells", "date_digits", "integer_digits"}:
            result[name] = {
                "kind": field.kind,
                "box": _union_box(field.cells).as_dict(),
                "cells": [cell.as_dict() for cell in field.cells],
            }
        elif field.kind == "checkbox_group":
            boxes = [box for _, box in field.options]
            result[name] = {
                "kind": field.kind,
                "box": _union_box(tuple(boxes)).as_dict(),
                "options": [
                    {"value": value, "box": box.as_dict()} for value, box in field.options
                ],
            }
    return result


def _parse_date_digits(digits: str) -> str | None:
    if len(digits) != 8 or not digits.isdigit():
        return None
    day = int(digits[0:2])
    month = int(digits[2:4])
    year = int(digits[4:8])
    try:
        return date(year, month, day).isoformat()
    except ValueError:
        return None


def _read_digit_field(
    canonical: Any,
    field: FieldDef,
    classifier: DigitClassifier,
    alignment: float,
    warnings: list[str],
) -> tuple[DigitFieldReading, dict[str, Any], float | None]:
    reading = read_digit_field(canonical, field, classifier)
    evidence = reading.as_dict()
    if not reading.has_ink:
        return reading, evidence, None
    confidence = round(reading.confidence * alignment, 4)
    if reading.gap:
        warnings.append(f"digit_gap:{field.name}")
    if reading.low_confidence:
        warnings.append(f"digit_low_confidence:{field.name}")
    return reading, evidence, confidence


def _read_date_field(
    canonical: Any,
    field: FieldDef,
    classifier: DigitClassifier,
    alignment: float,
    warnings: list[str],
    evidence: dict[str, Any],
    fields: dict[str, Any],
    confidence: dict[str, float | None],
) -> None:
    reading, field_evidence, field_confidence = _read_digit_field(
        canonical, field, classifier, alignment, warnings
    )
    cells = reading.cells
    all_cells_filled = len(cells) == len(field.cells) and all(
        not cell.empty and cell.digit is not None for cell in cells
    )
    raw_pattern = "".join(
        str(cell.digit) if (not cell.empty and cell.digit is not None) else "_"
        for cell in cells
    )
    field_evidence["raw_digits"] = raw_pattern if reading.has_ink else None
    evidence[field.name] = field_evidence
    if not reading.has_ink:
        return
    if not all_cells_filled:
        warnings.append(f"{field.name}_incomplete")
        return
    digits = "".join(str(cell.digit) for cell in cells)
    parsed = _parse_date_digits(digits)
    if parsed is None:
        warnings.append(f"{field.name}_invalid")
        return
    fields[field.name] = parsed
    confidence[field.name] = field_confidence


def _read_digit_value_field(
    canonical: Any,
    field: FieldDef,
    classifier: DigitClassifier,
    alignment: float,
    warnings: list[str],
    evidence: dict[str, Any],
    fields: dict[str, Any],
    confidence: dict[str, float | None],
) -> None:
    reading, field_evidence, field_confidence = _read_digit_field(
        canonical, field, classifier, alignment, warnings
    )
    evidence[field.name] = field_evidence
    if not reading.has_ink or reading.digits is None or reading.gap:
        return
    if field.kind == "integer_digits":
        if not reading.digits.isdigit():
            warnings.append(f"{field.name}_invalid")
            return
        fields[field.name] = int(reading.digits)
    else:
        fields[field.name] = reading.digits
    confidence[field.name] = field_confidence
    if not (field.min_digits <= len(reading.digits) <= field.max_digits):
        warnings.append(f"digit_count_out_of_range:{field.name}")


def _read_checkbox_field(
    canonical: Any,
    field: FieldDef,
    alignment: float,
    warnings: list[str],
    evidence: dict[str, Any],
    fields: dict[str, Any],
    confidence: dict[str, float | None],
) -> None:
    reading = read_checkbox_group(canonical, field)
    evidence[field.name] = reading.as_dict()
    if reading.ambiguous:
        warnings.append(f"{field.name}_ambiguous")
    if reading.value is not None:
        fields[field.name] = reading.value
        confidence[field.name] = round(reading.confidence * alignment, 4)


def _extract_template_fields(
    canonical: Any,
    template: FormTemplate,
    classifier: DigitClassifier,
    alignment: float,
    warnings: list[str],
    evidence: dict[str, Any],
    handwriting: HandwritingRecognizer | None,
    reference: np.ndarray | None,
) -> tuple[dict[str, Any], dict[str, float | None], dict[str, str | None]]:
    fields: dict[str, Any] = {name: None for name in FIELD_ORDER}
    confidence: dict[str, float | None] = {name: None for name in FIELD_ORDER}
    nrc_digits: dict[str, str | None] = {"township": None, "serial": None}
    nrc_confidences: list[float] = []
    digit_warnings: list[str] = []

    for name, field in template.fields.items():
        if field.kind == "manual":
            evidence[name] = {
                "kind": "manual",
                "note": "human-entered; optional local suggestion (D18/D51)",
            }
            if handwriting is not None and name in HANDWRITING_FIELDS:
                reading = read_handwriting_field(
                    canonical,
                    field,
                    handwriting,
                    reference=reference,
                )
                if (
                    reading is not None
                    and reading.text
                    and reading.confidence >= MIN_SUGGESTION_CONFIDENCE
                ):
                    fields[name] = reading.text
                    confidence[name] = round(reading.confidence * alignment, 4)
                    warnings.append(f"handwriting_suggested:{name}")
                    evidence[name]["handwriting"] = reading.as_dict()
            continue
        if name in _NRC_GROUPS:
            json_name = _NRC_GROUPS[name]
            reading, group_evidence, group_confidence = _read_digit_field(
                canonical, field, classifier, alignment, digit_warnings
            )
            evidence[name] = group_evidence
            if (
                reading.has_ink
                and reading.digits is not None
                and not reading.gap
            ):
                nrc_digits[json_name] = reading.digits
                if len(reading.digits) < field.min_digits:
                    digit_warnings.append(f"digit_count_below_minimum:{name}")
                if len(reading.digits) > field.max_digits:
                    digit_warnings.append(f"digit_count_above_maximum:{name}")
            if reading.has_ink and group_confidence is not None:
                nrc_confidences.append(group_confidence)
            continue
        if field.kind == "date_digits":
            _read_date_field(
                canonical,
                field,
                classifier,
                alignment,
                digit_warnings,
                evidence,
                fields,
                confidence,
            )
        elif field.kind in {"digit_cells", "integer_digits"}:
            _read_digit_value_field(
                canonical,
                field,
                classifier,
                alignment,
                digit_warnings,
                evidence,
                fields,
                confidence,
            )
        elif field.kind == "checkbox_group":
            _read_checkbox_field(
                canonical,
                field,
                alignment,
                warnings,
                evidence,
                fields,
                confidence,
            )
        else:  # pragma: no cover - template validation rejects unknown kinds
            raise ValueError(f"unsupported field kind '{field.kind}' for '{name}'")

    for group_name in _NRC_GROUPS:
        if group_name not in evidence:
            evidence[group_name] = {"digits": None, "note": "not defined in template"}
    if nrc_confidences:
        confidence["nrc_number"] = round(
            float(sum(nrc_confidences) / len(nrc_confidences)), 4
        )

    warnings.extend(digit_warnings)
    return fields, confidence, nrc_digits


def extract_form(
    source: bytes | bytearray | str | Path,
    *,
    template: FormTemplate | str | Path | None = None,
    classifier: DigitClassifier | None = None,
    handwriting: HandwritingRecognizer | None = None,
) -> ExtractionResult:
    """Run the local extraction pipeline on one form image.

    Returns all 45 D48 field keys with ``None`` for fields that are human-entered,
    uploader-owned or absent from the template, and per-field confidence. Selected manual
    text fields may carry a D51 handwriting suggestion for mandatory human verification.
    The engine never writes to the database and never calls RPA.
    """
    started = time.perf_counter()
    resolved_template = _resolve_template(template)
    resolved_classifier = classifier if classifier is not None else _default_classifier()
    resolved_handwriting = (
        handwriting if handwriting is not None else _default_handwriting()
    )
    reference = _template_reference(resolved_template)
    page = preprocess_image(source, resolved_template)
    preprocessed_at = time.perf_counter()

    warnings = list(page.warnings)
    reliable_alignment = not any(
        warning in _UNRELIABLE_PAGE_WARNINGS for warning in page.warnings
    )
    alignment = page.alignment_confidence
    fields: dict[str, Any] = {name: None for name in FIELD_ORDER}
    confidence: dict[str, float | None] = {name: None for name in FIELD_ORDER}
    nrc_digits: dict[str, str | None] = {"township": None, "serial": None}
    evidence: dict[str, Any] = {}
    read_warnings: list[str] = []

    read_fields, read_confidence, read_nrc = _extract_template_fields(
        page.canonical,
        resolved_template,
        resolved_classifier,
        alignment,
        read_warnings,
        evidence,
        resolved_handwriting,
        reference,
    )

    # When the page frame/orientation is unreliable no machine value is returned;
    # evidence still records what was seen for diagnostics (backend drops evidence).
    if reliable_alignment:
        fields = read_fields
        confidence = read_confidence
        nrc_digits = read_nrc
        warnings.extend(read_warnings)

    finished = time.perf_counter()
    total_ms = (finished - started) * 1000.0
    preprocess_ms = (preprocessed_at - started) * 1000.0
    return ExtractionResult(
        fields=fields,
        confidence=confidence,
        nrc_digits=nrc_digits,
        template_id=resolved_template.template_id,
        template_version=resolved_template.version,
        engine_version=ENGINE_VERSION,
        warnings=warnings,
        image={
            "original_size": list(page.original_size),
            "canonical_size": [resolved_template.width, resolved_template.height],
            "page": page.detection.as_dict(),
        },
        field_boxes=_field_boxes(resolved_template),
        evidence=evidence,
        timings_ms={
            "preprocess": round(preprocess_ms, 2),
            "extract": round((finished - preprocessed_at) * 1000.0, 2),
            "total": round(total_ms, 2),
        },
    )
