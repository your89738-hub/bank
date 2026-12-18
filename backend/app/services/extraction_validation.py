"""Phase 7 field assembly and Python validation (§5 steps 5–7, D10, D13, D18, D48).

The local engine returns what it read; this module enforces the contract around that
result, assembles the uploader's branch (D13), validates formats and cross-field rules
(D10, §6.2) and turns engine warnings into explicit issues. It never invents a value for
a human-entered field (`full_name`, `address`, NRC letters, and `phone_number` on the
real template) — those stay missing until the step-8 verification screen.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date
from typing import Any

from pydantic import ValidationError

from app.models.customer import (
    MAX_DEPOSIT_MMK,
    NRC_PATTERN,
    ExtractedFields,
    FieldConfidence,
    check_date_of_birth,
    check_nrc,
    check_phone,
)
from app.models.enums import Branch, IssueSeverity
from app.models.extraction import FIELD_KEYS, NrcDigits, ValidationIssue, ValidationReport
from app.models.fields import (
    DATE_FIELDS,
    ENUM_FIELD_VALUES,
    FIELD_LABELS,
    PASSING_REQUIRED_FIELDS,
    PROVISIONAL_TEMPLATE_VERSION,
    is_handwriting_capable,
    is_machine_capable,
)
from app.services.engine import EngineContractError

_REQUIRED_TOP = {
    "engine_version",
    "template_version",
    "fields",
    "confidence",
    "nrc_digits",
    "warnings",
    "image",
    "field_boxes",
    "timings_ms",
}
_MANUAL_VALUE_KEYS = ("full_name", "nrc_number", "address", "branch")
_LOW_CONFIDENCE_THRESHOLD = 0.75
_LOW_CONFIDENCE_MESSAGE = (
    "The value was read with low confidence; verify it against the scan."
)
_LOW_CONFIDENCE_DIGITS_MESSAGE = (
    "One or more digits were read with low confidence; verify against the scan."
)
_HANDWRITING_WARNING_PREFIX = "handwriting_suggested:"


@dataclass(frozen=True)
class ParsedExtraction:
    """Validated engine payload, before backend assembly and semantic validation."""

    fields: ExtractedFields
    confidence: FieldConfidence
    nrc_digits: NrcDigits
    warnings: list[str]
    template_version: str
    engine_version: str
    image: dict[str, Any]
    field_boxes: dict[str, Any]
    timings_ms: dict[str, float]


@dataclass(frozen=True)
class ValidatedExtraction:
    """The assembled draft plus its validation report."""

    fields: ExtractedFields
    validation: ValidationReport


def _require_mapping(value: Any, name: str) -> Mapping[str, Any]:
    if not isinstance(value, Mapping):
        raise EngineContractError(f"engine result '{name}' must be an object")
    return value


def _require_version(raw: Mapping[str, Any], name: str, limit: int) -> str:
    value = raw.get(name)
    if not isinstance(value, str) or not value.strip() or len(value) > limit:
        raise EngineContractError(f"engine result '{name}' is missing or invalid")
    return value.strip()


def parse_engine_result(raw: Mapping[str, Any]) -> ParsedExtraction:
    """Validate the Phase 6 output contract before anything is stored."""
    if not isinstance(raw, Mapping):
        raise EngineContractError("engine result must be an object")
    missing = _REQUIRED_TOP - set(raw)
    if missing:
        raise EngineContractError(
            f"engine result is missing keys: {', '.join(sorted(missing))}"
        )

    template_version = _require_version(raw, "template_version", 32)
    engine_version = _require_version(raw, "engine_version", 64)

    raw_warnings = raw["warnings"]
    if not isinstance(raw_warnings, list) or not all(
        isinstance(item, str) for item in raw_warnings
    ):
        raise EngineContractError("engine warnings must be a list of strings")
    handwriting_suggested = {
        warning[len(_HANDWRITING_WARNING_PREFIX) :]
        for warning in raw_warnings
        if warning.startswith(_HANDWRITING_WARNING_PREFIX)
    }

    raw_fields = _require_mapping(raw["fields"], "fields")
    if set(raw_fields) != set(FIELD_KEYS):
        raise EngineContractError(
            "engine fields must contain exactly the 45 M CB form keys"
        )
    for key in FIELD_KEYS:
        value = raw_fields.get(key)
        machine_capable = is_machine_capable(key, template_version)
        handwriting = (
            is_handwriting_capable(key, template_version)
            and key in handwriting_suggested
        )
        if not machine_capable:
            if value is not None:
                if handwriting:
                    if not isinstance(value, str):
                        raise EngineContractError(
                            f"engine handwriting field '{key}' must be text"
                        )
                    continue
                if key in _MANUAL_VALUE_KEYS:
                    # D18/D51: free text is only accepted with an explicit D51 warning.
                    raise EngineContractError(
                        f"engine must not return a value for '{key}'"
                    )
                if template_version != PROVISIONAL_TEMPLATE_VERSION and key in {
                    "phone_number",
                    "initial_deposit",
                }:
                    raise EngineContractError(
                        f"template '{template_version}' cannot machine-read '{key}'"
                    )
                raise EngineContractError(
                    f"engine must not return a value for human-owned field '{key}'"
                )
            elif handwriting and key in handwriting_suggested:
                continue
            continue
        if key in DATE_FIELDS:
            if value is not None and not isinstance(value, str):
                raise EngineContractError(f"engine field '{key}' must be text or null")
        elif key in ENUM_FIELD_VALUES:
            if value is not None and (
                not isinstance(value, str) or value not in ENUM_FIELD_VALUES[key]
            ):
                raise EngineContractError(
                    f"engine {key} is outside the fixed vocabulary"
                )
        elif key == "phone_number":
            if value is not None and not isinstance(value, str):
                raise EngineContractError(
                    f"engine field '{key}' must be text or null"
                )
        elif key == "initial_deposit" and value is not None and (
            isinstance(value, bool) or not isinstance(value, int) or value < 0
        ):
            raise EngineContractError(
                "engine initial_deposit must be a non-negative integer"
            )
    try:
        fields = ExtractedFields.model_validate(dict(raw_fields))
    except ValidationError as exc:
        raise EngineContractError("engine fields do not match the extracted shape") from exc

    raw_confidence = _require_mapping(raw["confidence"], "confidence")
    if set(raw_confidence) != set(FIELD_KEYS):
        raise EngineContractError(
            "engine confidence must contain exactly the 45 M CB form keys"
        )
    for key in FIELD_KEYS:
        value = raw_confidence.get(key)
        machine_capable = is_machine_capable(key, template_version)
        handwriting = (
            is_handwriting_capable(key, template_version)
            and key in handwriting_suggested
        )
        allowed = key == "nrc_number" or machine_capable or handwriting
        if value is not None and not allowed:
            raise EngineContractError(
                f"engine must not score human-owned field '{key}'"
            )
        if (
            (machine_capable or handwriting)
            and raw_fields.get(key) is not None
            and value is None
        ):
            raise EngineContractError(f"engine field '{key}' has a value without confidence")
    try:
        confidence = FieldConfidence.model_validate(dict(raw_confidence))
    except ValidationError as exc:
        raise EngineContractError("engine confidence values must be between 0 and 1") from exc

    raw_nrc = _require_mapping(raw["nrc_digits"], "nrc_digits")
    if set(raw_nrc) != {"township", "serial"}:
        raise EngineContractError("engine nrc_digits must have township and serial keys")
    for key in ("township", "serial"):
        value = raw_nrc.get(key)
        if value is not None and not isinstance(value, str):
            raise EngineContractError(f"engine nrc_digits.{key} must be text or null")
    try:
        nrc_digits = NrcDigits.model_validate(dict(raw_nrc))
    except ValidationError as exc:
        raise EngineContractError("engine nrc_digits are invalid") from exc

    image = dict(_require_mapping(raw["image"], "image"))
    field_boxes = dict(_require_mapping(raw["field_boxes"], "field_boxes"))
    raw_timings = _require_mapping(raw["timings_ms"], "timings_ms")
    timings: dict[str, float] = {}
    for key, value in raw_timings.items():
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise EngineContractError("engine timings_ms values must be numbers")
        timings[str(key)] = round(float(value), 2)

    return ParsedExtraction(
        fields=fields,
        confidence=confidence,
        nrc_digits=nrc_digits,
        warnings=list(raw_warnings),
        template_version=template_version,
        engine_version=engine_version,
        image=image,
        field_boxes=field_boxes,
        timings_ms=timings,
    )


def _nrc_group_field(name: str) -> str:
    if name in {"nrc_township", "nrc_serial", "nrc_number"}:
        return "nrc_number"
    return name


def _field_label(name: str) -> str:
    return FIELD_LABELS.get(name, name.replace("_", " ").capitalize())


def _warning_to_issue(warning: str) -> tuple[ValidationIssue, str | None]:
    """Map one engine warning string to a stable validation issue."""
    if warning == "page_frame_not_detected":
        return (
            ValidationIssue(
                field=None,
                code="page_frame_not_detected",
                message="The printed page frame was not detected; machine values were withheld.",
                severity=IssueSeverity.ERROR,
            ),
            None,
        )
    if warning == "page_orientation_suspect":
        return (
            ValidationIssue(
                field=None,
                code="page_orientation_suspect",
                message=(
                    "The scan does not match the form template with enough certainty; "
                    "machine values were withheld."
                ),
                severity=IssueSeverity.ERROR,
            ),
            None,
        )
    if warning == "page_orientation_unverified":
        return (
            ValidationIssue(
                field=None,
                code="page_orientation_unverified",
                message=(
                    "The scan orientation could not be verified against the form template; "
                    "machine values were withheld."
                ),
                severity=IssueSeverity.ERROR,
            ),
            None,
        )

    if warning.startswith(_HANDWRITING_WARNING_PREFIX):
        source = warning[len(_HANDWRITING_WARNING_PREFIX) :]
        if source in FIELD_KEYS:
            return (
                ValidationIssue(
                    field=source,
                    code="handwriting_suggested",
                    message=(
                        f"{_field_label(source)} was suggested by local handwriting "
                        "recognition; the user must verify it against the scan."
                    ),
                    severity=IssueSeverity.WARNING,
                ),
                source,
            )

    for suffix, kind, message_template in (
        ("_invalid", "invalid", "{label} was marked but is not a valid date."),
        ("_incomplete", "incomplete", "{label} is missing one or more digits."),
        (
            "_ambiguous",
            "ambiguous",
            "The {label} checkbox group is ambiguous; the user must choose.",
        ),
    ):
        if warning.endswith(suffix):
            source = warning[: -len(suffix)]
            if source in FIELD_KEYS:
                return (
                    ValidationIssue(
                        field=source,
                        code=f"{source}{suffix}",
                        message=message_template.format(label=_field_label(source)),
                        severity=IssueSeverity.ERROR,
                    ),
                    source,
                )

    for prefix, code, message in (
        ("digit_gap:", "digit_gap", "One or more digit cells were skipped."),
        (
            "digit_count_below_minimum:",
            "digit_count_below_minimum",
            "Fewer digits were read than this field expects.",
        ),
        (
            "digit_count_above_maximum:",
            "digit_count_above_maximum",
            "More digits were read than this field allows.",
        ),
        (
            "digit_count_out_of_range:",
            "digit_count_out_of_range",
            "The number of read digits is outside this field's range.",
        ),
        (
            "digit_low_confidence:",
            "low_confidence_read",
            _LOW_CONFIDENCE_DIGITS_MESSAGE,
        ),
    ):
        if warning.startswith(prefix):
            source = warning[len(prefix) :]
            field_name = _nrc_group_field(source)
            return (
                ValidationIssue(
                    field=field_name,
                    code=code,
                    message=message,
                    severity=IssueSeverity.WARNING,
                ),
                field_name,
            )

    return (
        ValidationIssue(
            field=None,
            code="engine_warning",
            message=f"Extraction engine warning: {warning[:200]}",
            severity=IssueSeverity.WARNING,
        ),
        None,
    )


def validate_extraction(
    parsed: ParsedExtraction,
    *,
    uploader_branch: Branch,
    today: date | None = None,
) -> ValidatedExtraction:
    """Assemble the fields and apply §5 step 6 checks.

    Branch always comes from the uploader's profile (D13). Errors mark present values
    that fail a rule or machine fields that were not usable; warnings mark expected
    human entry and engine caveats. `passed` is true only when the six required fields
    are present and no error-level issue remains; `initial_deposit` and the extended
    M CB fields are optional (D48).
    """
    issues: list[ValidationIssue] = []
    seen: set[tuple[str | None, str, IssueSeverity]] = set()
    missing: set[str] = set()
    engine_issue_fields: set[str] = set()

    def add_issue(issue: ValidationIssue) -> None:
        key = (issue.field, issue.code, issue.severity)
        if key not in seen:
            seen.add(key)
            issues.append(issue)

    handwriting_fields: set[str] = set()
    for warning in parsed.warnings:
        issue, field_name = _warning_to_issue(warning)
        if field_name is not None:
            engine_issue_fields.add(field_name)
        add_issue(issue)
        if warning.startswith(_HANDWRITING_WARNING_PREFIX):
            suggested = warning[len(_HANDWRITING_WARNING_PREFIX) :]
            if suggested in FIELD_KEYS:
                handwriting_fields.add(suggested)
                add_issue(
                    ValidationIssue(
                        field=suggested,
                        code="human_verification_required",
                        message=(
                            "Machine-suggested handwriting must be verified by the user."
                        ),
                        severity=IssueSeverity.WARNING,
                    )
                )

    payload = parsed.fields.model_dump()
    confidence = parsed.confidence.model_dump()
    provisional = parsed.template_version == PROVISIONAL_TEMPLATE_VERSION

    # --- low-confidence fail-safe (D46) --------------------------------------------
    def add_low_confidence(field_name: str) -> None:
        add_issue(
            ValidationIssue(
                field=field_name,
                code="low_confidence_read",
                message=_LOW_CONFIDENCE_MESSAGE,
                severity=IssueSeverity.WARNING,
            )
        )

    for key in FIELD_KEYS:
        machine_capable = is_machine_capable(key, parsed.template_version)
        if not machine_capable and key not in handwriting_fields:
            continue
        score = confidence.get(key)
        if (
            payload.get(key) is not None
            and score is not None
            and score < _LOW_CONFIDENCE_THRESHOLD
        ):
            add_low_confidence(key)
    nrc_conf = confidence.get("nrc_number")
    if (
        (parsed.nrc_digits.township is not None or parsed.nrc_digits.serial is not None)
        and nrc_conf is not None
        and nrc_conf < _LOW_CONFIDENCE_THRESHOLD
    ):
        add_low_confidence("nrc_number")

    if parsed.fields.branch is not None and parsed.fields.branch != uploader_branch:
        add_issue(
            ValidationIssue(
                field="branch",
                code="branch_mismatch",
                message="Branch must come from the uploader's profile, not the form.",
                severity=IssueSeverity.ERROR,
            )
        )
    payload["branch"] = uploader_branch

    # --- human-entered fields (D18) ------------------------------------------------
    full_name = payload.get("full_name")
    if full_name is None:
        missing.add("full_name")
        add_issue(
            ValidationIssue(
                field="full_name",
                code="human_entry_required",
                message="Full name is entered by the user at verification.",
                severity=IssueSeverity.WARNING,
            )
        )
    elif not str(full_name).strip():
        missing.add("full_name")
        add_issue(
            ValidationIssue(
                field="full_name",
                code="invalid_full_name",
                message="Full name cannot be blank.",
                severity=IssueSeverity.ERROR,
            )
        )

    address = payload.get("address")
    if address is None:
        missing.add("address")
        add_issue(
            ValidationIssue(
                field="address",
                code="human_entry_required",
                message="Address is entered by the user at verification.",
                severity=IssueSeverity.WARNING,
            )
        )
    elif not str(address).strip():
        missing.add("address")
        add_issue(
            ValidationIssue(
                field="address",
                code="invalid_address",
                message="Address cannot be blank.",
                severity=IssueSeverity.ERROR,
            )
        )

    nrc_number = payload.get("nrc_number")
    if nrc_number is None:
        missing.add("nrc_number")
        add_issue(
            ValidationIssue(
                field="nrc_number",
                code="nrc_letters_required",
                message="NRC letters are typed by the user; digit groups are prefilled.",
                severity=IssueSeverity.WARNING,
            )
        )
    else:
        try:
            check_nrc(str(nrc_number))
        except ValueError as exc:
            add_issue(
                ValidationIssue(
                    field="nrc_number",
                    code="invalid_nrc_number",
                    message=str(exc),
                    severity=IssueSeverity.ERROR,
                )
            )

    # --- phone number (manual on the real template, digits on v1-provisional) -----
    phone = payload.get("phone_number")
    if provisional:
        if phone is None:
            missing.add("phone_number")
            if "phone_number" not in engine_issue_fields:
                add_issue(
                    ValidationIssue(
                        field="phone_number",
                        code="not_recognized",
                        message="Phone number was not read from the form.",
                        severity=IssueSeverity.WARNING,
                    )
                )
        else:
            try:
                check_phone(str(phone))
            except ValueError as exc:
                add_issue(
                    ValidationIssue(
                        field="phone_number",
                        code="invalid_phone_number",
                        message=str(exc),
                        severity=IssueSeverity.ERROR,
                    )
                )
    else:
        if phone is None:
            missing.add("phone_number")
            add_issue(
                ValidationIssue(
                    field="phone_number",
                    code="human_entry_required",
                    message="Phone number is entered by the user at verification.",
                    severity=IssueSeverity.WARNING,
                )
            )
        else:
            try:
                check_phone(str(phone))
            except ValueError as exc:
                add_issue(
                    ValidationIssue(
                        field="phone_number",
                        code="invalid_phone_number",
                        message=str(exc),
                        severity=IssueSeverity.ERROR,
                    )
                )

    # --- machine-read required fields ---------------------------------------------
    dob = payload.get("date_of_birth")
    if dob is None:
        missing.add("date_of_birth")
        if "date_of_birth" not in engine_issue_fields:
            add_issue(
                ValidationIssue(
                    field="date_of_birth",
                    code="not_recognized",
                    message="Date of birth was not read from the form.",
                    severity=IssueSeverity.WARNING,
                )
            )
    else:
        try:
            check_date_of_birth(dob, today=today)
        except ValueError as exc:
            add_issue(
                ValidationIssue(
                    field="date_of_birth",
                    code="invalid_date_of_birth",
                    message=str(exc),
                    severity=IssueSeverity.ERROR,
                )
            )

    if payload.get("account_type") is None:
        missing.add("account_type")
        if "account_type" not in engine_issue_fields:
            add_issue(
                ValidationIssue(
                    field="account_type",
                    code="not_recognized",
                    message="Account type was not read from the form.",
                    severity=IssueSeverity.WARNING,
                )
            )

    deposit = payload.get("initial_deposit")
    if deposit is not None:
        if deposit < 0:
            add_issue(
                ValidationIssue(
                    field="initial_deposit",
                    code="invalid_initial_deposit",
                    message="Initial deposit cannot be negative.",
                    severity=IssueSeverity.ERROR,
                )
            )
        elif deposit > MAX_DEPOSIT_MMK:
            add_issue(
                ValidationIssue(
                    field="initial_deposit",
                    code="initial_deposit_out_of_range",
                    message=f"Initial deposit cannot exceed {MAX_DEPOSIT_MMK:,} kyat.",
                    severity=IssueSeverity.ERROR,
                )
            )

    # --- NRC digit groups and cross-field consistency ------------------------------
    township = parsed.nrc_digits.township
    serial = parsed.nrc_digits.serial
    if township is not None and not (
        township.isdigit() and 1 <= len(township) <= 2
    ):
        add_issue(
            ValidationIssue(
                field="nrc_number",
                code="invalid_nrc_township",
                message="NRC township number must be 1-2 digits.",
                severity=IssueSeverity.ERROR,
            )
        )
    if serial is not None and not (serial.isdigit() and len(serial) == 6):
        add_issue(
            ValidationIssue(
                field="nrc_number",
                code="invalid_nrc_serial",
                message="NRC serial number must be exactly 6 digits.",
                severity=IssueSeverity.ERROR,
            )
        )
    if nrc_number is None:
        if township is None and serial is None:
            if provisional:
                add_issue(
                    ValidationIssue(
                        field="nrc_number",
                        code="nrc_digits_missing",
                        message="No NRC digit groups were read from the form.",
                        severity=IssueSeverity.WARNING,
                    )
                )
        elif township is None or serial is None:
            add_issue(
                ValidationIssue(
                    field="nrc_number",
                    code="nrc_digits_incomplete",
                    message="Only part of the NRC digit groups was read.",
                    severity=IssueSeverity.WARNING,
                )
            )
    elif NRC_PATTERN.match(str(nrc_number)):
        typed = str(nrc_number)
        typed_township, _, tail = typed.partition("/")
        typed_serial = tail[-6:]
        if township is not None and township != typed_township:
            add_issue(
                ValidationIssue(
                    field="nrc_number",
                    code="nrc_digits_mismatch",
                    message="Typed NRC does not match the recognised township digits.",
                    severity=IssueSeverity.ERROR,
                )
            )
        if serial is not None and serial != typed_serial:
            add_issue(
                ValidationIssue(
                    field="nrc_number",
                    code="nrc_digits_mismatch",
                    message="Typed NRC does not match the recognised serial digits.",
                    severity=IssueSeverity.ERROR,
                )
            )

    try:
        assembled = ExtractedFields.model_validate(payload)
    except ValidationError as exc:
        raise EngineContractError("assembled extraction fields are invalid") from exc

    missing_fields = [name for name in FIELD_KEYS if name in missing]
    passed = (
        not any(name in missing for name in PASSING_REQUIRED_FIELDS)
        and not any(issue.severity is IssueSeverity.ERROR for issue in issues)
    )
    return ValidatedExtraction(
        fields=assembled,
        validation=ValidationReport(
            passed=passed,
            issues=issues,
            missing_fields=missing_fields,
        ),
    )


__all__ = [
    "ParsedExtraction",
    "ValidatedExtraction",
    "parse_engine_result",
    "validate_extraction",
]
