"""Orchestration: preprocess a form, read allowed fields and assemble the D10 shape."""

from __future__ import annotations

import time
from dataclasses import dataclass
from datetime import date
from functools import lru_cache
from pathlib import Path
from typing import Any

from pipeline.checkbox import read_checkbox_group
from pipeline.digits import (
    DigitClassifier,
    DigitFieldReading,
    read_digit_field,
)
from pipeline.preprocess import preprocess_image
from pipeline.template import Box, FieldDef, FormTemplate, load_template

ENGINE_VERSION = "openflow-ai-0.6.0"

# Page-level warnings that mean the canonical warp cannot be trusted: machine
# values are withheld (evidence is still recorded for diagnostics) under D46.
_UNRELIABLE_PAGE_WARNINGS = frozenset(
    {
        "page_frame_not_detected",
        "page_orientation_suspect",
        "page_orientation_unverified",
    }
)

FIELD_ORDER = (
    "full_name",
    "nrc_number",
    "date_of_birth",
    "phone_number",
    "address",
    "branch",
    "account_type",
    "initial_deposit",
)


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


def _extract_digit_fields(
    canonical: Any,
    template: FormTemplate,
    classifier: DigitClassifier,
    alignment: float,
    fields: dict[str, Any],
    confidence: dict[str, float | None],
    nrc_digits: dict[str, str | None],
    warnings: list[str],
    evidence: dict[str, Any],
) -> None:
    manual_names = [
        name
        for name, field in template.fields.items()
        if field.kind == "manual"
    ]
    for name in manual_names:
        evidence[name] = {"kind": "manual", "note": "human-entered (D18)"}

    required = ("date_of_birth", "phone_number", "account_type", "initial_deposit")
    for name in required:
        if name not in template.fields:
            raise ValueError(f"template is missing required field '{name}'")

    # --- NRC digit groups (letters are typed by the user at step 8, D18) ---
    nrc_confidences: list[float] = []
    for group_name, json_name in (("nrc_township", "township"), ("nrc_serial", "serial")):
        field = template.fields.get(group_name)
        if field is None:
            nrc_digits[json_name] = None
            evidence[group_name] = {"digits": None, "note": "not defined in template"}
            continue
        reading, group_evidence, group_confidence = _read_digit_field(
            canonical, field, classifier, alignment, warnings
        )
        evidence[group_name] = group_evidence
        if reading.has_ink and reading.digits is not None and not reading.gap:
            nrc_digits[json_name] = reading.digits
            if len(reading.digits) < field.min_digits:
                warnings.append(f"digit_count_below_minimum:{group_name}")
            if len(reading.digits) > field.max_digits:
                warnings.append(f"digit_count_above_maximum:{group_name}")
            if group_confidence is not None:
                nrc_confidences.append(group_confidence)
    if nrc_confidences:
        confidence["nrc_number"] = round(float(sum(nrc_confidences) / len(nrc_confidences)), 4)

    # --- Date of birth: exactly 8 digits DDMMYYYY ---
    dob_field = template.fields["date_of_birth"]
    dob_reading, dob_evidence, dob_confidence = _read_digit_field(
        canonical, dob_field, classifier, alignment, warnings
    )
    cells = dob_reading.cells
    all_cells_filled = len(cells) == 8 and all(
        not cell.empty and cell.digit is not None for cell in cells
    )
    raw_pattern = "".join(
        str(cell.digit) if (not cell.empty and cell.digit is not None) else "_" for cell in cells
    )
    dob_evidence["raw_digits"] = raw_pattern if dob_reading.has_ink else None
    evidence["date_of_birth"] = dob_evidence
    if dob_reading.has_ink:
        if all_cells_filled:
            digits = "".join(str(cell.digit) for cell in cells)
            parsed = _parse_date_digits(digits)
            if parsed is None:
                warnings.append("date_of_birth_invalid")
            else:
                fields["date_of_birth"] = parsed
                confidence["date_of_birth"] = dob_confidence
        else:
            warnings.append("date_of_birth_incomplete")

    # --- Phone number ---
    phone_field = template.fields["phone_number"]
    phone_reading, phone_evidence, phone_confidence = _read_digit_field(
        canonical, phone_field, classifier, alignment, warnings
    )
    evidence["phone_number"] = phone_evidence
    if phone_reading.has_ink and phone_reading.digits is not None and not phone_reading.gap:
        fields["phone_number"] = phone_reading.digits
        confidence["phone_number"] = phone_confidence
        if not (phone_field.min_digits <= len(phone_reading.digits) <= phone_field.max_digits):
            warnings.append("digit_count_out_of_range:phone_number")

    # --- Initial deposit (whole kyat) ---
    deposit_field = template.fields["initial_deposit"]
    deposit_reading, deposit_evidence, deposit_confidence = _read_digit_field(
        canonical, deposit_field, classifier, alignment, warnings
    )
    evidence["initial_deposit"] = deposit_evidence
    if (
        deposit_reading.has_ink
        and deposit_reading.digits is not None
        and not deposit_reading.gap
    ):
        fields["initial_deposit"] = int(deposit_reading.digits)
        confidence["initial_deposit"] = deposit_confidence
        if not (
            deposit_field.min_digits
            <= len(deposit_reading.digits)
            <= deposit_field.max_digits
        ):
            warnings.append("digit_count_out_of_range:initial_deposit")


def extract_form(
    source: bytes | bytearray | str | Path,
    *,
    template: FormTemplate | str | Path | None = None,
    classifier: DigitClassifier | None = None,
) -> ExtractionResult:
    """Run the local extraction pipeline on one form image.

    Returns the eight D10 field keys with ``None`` for human-entered/uploader-owned
    fields and per-field confidence, plus digit groups, evidence, boxes and warnings.
    The engine never writes to the database and never calls RPA.
    """
    started = time.perf_counter()
    resolved_template = _resolve_template(template)
    resolved_classifier = classifier if classifier is not None else _default_classifier()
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
    read_fields: dict[str, Any] = {name: None for name in FIELD_ORDER}
    read_confidence: dict[str, float | None] = {name: None for name in FIELD_ORDER}
    read_nrc: dict[str, str | None] = {"township": None, "serial": None}
    read_warnings: list[str] = []
    evidence: dict[str, Any] = {}

    _extract_digit_fields(
        page.canonical,
        resolved_template,
        resolved_classifier,
        alignment,
        read_fields,
        read_confidence,
        read_nrc,
        read_warnings,
        evidence,
    )

    account_field = resolved_template.fields["account_type"]
    account_reading = read_checkbox_group(page.canonical, account_field)
    evidence["account_type"] = account_reading.as_dict()
    if account_reading.ambiguous:
        read_warnings.append("account_type_ambiguous")
    if account_reading.value is not None:
        read_fields["account_type"] = account_reading.value
        read_confidence["account_type"] = round(account_reading.confidence * alignment, 4)

    # When the page frame/orientation is unreliable no machine value is returned;
    # evidence still records what was seen for diagnostics (backend drops evidence).
    if reliable_alignment:
        fields = read_fields
        confidence = read_confidence
        nrc_digits = read_nrc
        warnings.extend(read_warnings)

    # Full name and address are never machine-read (D18); branch comes from the
    # uploader's profile (D13).
    fields["full_name"] = None
    fields["address"] = None
    fields["branch"] = None
    fields["nrc_number"] = None
    confidence["full_name"] = None
    confidence["address"] = None
    confidence["branch"] = None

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
