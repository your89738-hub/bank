"""Phase 7 engine-contract parsing and cross-field validation (§5 steps 5–7)."""

from __future__ import annotations

from dataclasses import replace
from datetime import date

import pytest

from app.models.customer import ExtractedFields
from app.models.enums import AccountType, Branch, IssueSeverity
from app.models.extraction import NrcDigits
from app.services.engine import EngineContractError
from app.services.extraction_validation import parse_engine_result, validate_extraction
from tests.fakes import make_engine_result

TODAY = date(2026, 12, 16)


def parsed(**field_overrides):
    return parse_engine_result(make_engine_result(fields=field_overrides))


def issue_keys(report) -> set[tuple[str | None, str, IssueSeverity]]:
    return {(issue.field, issue.code, issue.severity) for issue in report.issues}


# ------------------------------------------------------------------ contract


def test_parse_accepts_the_phase_6_output_contract() -> None:
    result = parse_engine_result(make_engine_result())

    assert result.engine_version == "openflow-ai-0.7.0"
    assert result.template_version == "v1-provisional"
    assert result.fields.full_name is None
    assert result.fields.address is None
    assert result.fields.branch is None
    assert result.fields.nrc_number is None
    assert result.fields.date_of_birth == date(1990, 5, 4)
    assert result.fields.phone_number == "09771234567"
    assert result.fields.account_type is AccountType.SAVINGS
    assert result.fields.initial_deposit == 50_000
    assert result.confidence.phone_number == 0.9
    assert result.confidence.nrc_number == 0.92
    assert result.nrc_digits == NrcDigits(township="12", serial="123456")
    assert result.image["page"]["method"] == "contour"
    assert result.timings_ms == {"preprocess": 12.5, "extract": 20.0, "total": 32.5}
    # Extra engine keys (template_id, evidence) are allowed and never stored.
    assert not hasattr(result, "evidence")


def test_parse_requires_every_top_level_key() -> None:
    payload = make_engine_result()
    payload.pop("warnings")

    with pytest.raises(EngineContractError):
        parse_engine_result(payload)


def test_parse_requires_exactly_the_45_field_keys() -> None:
    extra = make_engine_result()
    extra["fields"]["email"] = "a@b.c"
    missing = make_engine_result()
    missing["fields"].pop("address")

    with pytest.raises(EngineContractError):
        parse_engine_result(extra)
    with pytest.raises(EngineContractError):
        parse_engine_result(missing)


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("full_name", "Aung Aung"),
        ("address", "No. 12, Meiktila"),
        ("branch", "Meiktila"),
        ("nrc_number", "12/ABC(N)123456"),
    ],
)
def test_parse_rejects_machine_values_for_human_owned_fields(field: str, value: str) -> None:
    with pytest.raises(EngineContractError):
        parsed(**{field: value})


def test_parse_accepts_the_v2_real_template_payload() -> None:
    payload = make_engine_result(
        template_version="v2-mcb-2026",
        fields={"form_date": "2026-12-17", "currency": "MMK", "gender": "Male"},
        confidence={"form_date": 0.9, "currency": 0.95, "gender": 0.91},
    )
    result = parse_engine_result(payload)

    assert result.template_version == "v2-mcb-2026"
    assert result.fields.phone_number is None
    assert result.fields.initial_deposit is None
    assert result.fields.form_date == date(2026, 12, 17)
    assert result.confidence.phone_number is None
    assert result.nrc_digits == NrcDigits(township=None, serial=None)


def test_parse_rejects_provisional_only_machine_fields_on_the_real_template() -> None:
    payload = make_engine_result(template_version="v2-mcb-2026")
    payload["fields"]["phone_number"] = "09771234567"
    payload["confidence"]["phone_number"] = 0.9
    with pytest.raises(EngineContractError):
        parse_engine_result(payload)

    deposit = make_engine_result(template_version="v2-mcb-2026")
    deposit["fields"]["initial_deposit"] = 50000
    deposit["confidence"]["initial_deposit"] = 0.9
    with pytest.raises(EngineContractError):
        parse_engine_result(deposit)


def test_validate_v2_reports_human_entry_phone_and_optional_deposit() -> None:
    payload = make_engine_result(
        template_version="v2-mcb-2026",
        fields={"form_date": "2026-12-17", "currency": "MMK"},
        confidence={"form_date": 0.9, "currency": 0.95},
    )
    report = validate_extraction(
        parse_engine_result(payload),
        uploader_branch=Branch.MEIKTILA,
        today=TODAY,
    ).validation

    issues = issue_keys(report)
    assert ("phone_number", "human_entry_required", IssueSeverity.WARNING) in issues
    assert "phone_number" in report.missing_fields
    assert "initial_deposit" not in report.missing_fields
    assert ("nrc_number", "nrc_digits_missing", IssueSeverity.WARNING) not in issues


def test_validate_maps_extended_field_warnings_generically() -> None:
    payload = make_engine_result(
        template_version="v2-mcb-2026",
        fields={"form_date": None, "gender": None},
        confidence={"form_date": None, "gender": None},
        warnings=["form_date_invalid", "gender_ambiguous", "digit_gap:minor_date_of_birth"],
    )
    report = validate_extraction(
        parse_engine_result(payload),
        uploader_branch=Branch.MEIKTILA,
        today=TODAY,
    ).validation

    issues = issue_keys(report)
    assert ("form_date", "form_date_invalid", IssueSeverity.ERROR) in issues
    assert ("gender", "gender_ambiguous", IssueSeverity.ERROR) in issues
    assert ("minor_date_of_birth", "digit_gap", IssueSeverity.WARNING) in issues


def test_parse_rejects_account_type_outside_fixed_vocabulary() -> None:
    with pytest.raises(EngineContractError):
        parsed(account_type="Fixed")


@pytest.mark.parametrize("deposit", [-1, True, "50000"])
def test_parse_rejects_invalid_deposit_types(deposit: object) -> None:
    with pytest.raises(EngineContractError):
        parsed(initial_deposit=deposit)


def test_parse_rejects_value_without_confidence() -> None:
    payload = make_engine_result(confidence={"phone_number": None})

    with pytest.raises(EngineContractError):
        parse_engine_result(payload)


@pytest.mark.parametrize("field", ["full_name", "address", "branch"])
def test_parse_rejects_confidence_for_human_owned_fields(field: str) -> None:
    payload = make_engine_result(confidence={field: 0.5})

    with pytest.raises(EngineContractError):
        parse_engine_result(payload)


def test_parse_rejects_confidence_outside_unit_interval() -> None:
    payload = make_engine_result(confidence={"phone_number": 1.4})

    with pytest.raises(EngineContractError):
        parse_engine_result(payload)


def test_parse_requires_exactly_45_confidence_keys() -> None:
    payload = make_engine_result()
    payload["confidence"].pop("full_name")

    with pytest.raises(EngineContractError):
        parse_engine_result(payload)


def test_parse_rejects_malformed_nrc_digits() -> None:
    wrong_type = make_engine_result()
    wrong_type["nrc_digits"] = {"township": 12, "serial": "123456"}
    missing_key = make_engine_result()
    missing_key["nrc_digits"] = {"township": "12"}
    extra_key = make_engine_result()
    extra_key["nrc_digits"] = {"township": "12", "serial": "123456", "region": "x"}

    for payload in (wrong_type, missing_key, extra_key):
        with pytest.raises(EngineContractError):
            parse_engine_result(payload)


@pytest.mark.parametrize("warnings", ["oops", [1], [None]])
def test_parse_rejects_bad_warnings(warnings: object) -> None:
    payload = make_engine_result()
    payload["warnings"] = warnings

    with pytest.raises(EngineContractError):
        parse_engine_result(payload)


@pytest.mark.parametrize("timings", [{"total": "fast"}, {"total": True}])
def test_parse_rejects_bad_timings(timings: dict) -> None:
    payload = make_engine_result()
    payload["timings_ms"] = timings

    with pytest.raises(EngineContractError):
        parse_engine_result(payload)


@pytest.mark.parametrize("key", ["template_version", "engine_version"])
def test_parse_rejects_empty_versions(key: str) -> None:
    payload = make_engine_result(**{key: "  "})

    with pytest.raises(EngineContractError):
        parse_engine_result(payload)


def test_parse_rejects_invalid_date_string() -> None:
    with pytest.raises(EngineContractError):
        parsed(date_of_birth="2026-13-40")


# ----------------------------------------------------------------- validation


def test_validate_assembles_uploader_branch_and_reports_human_fields_missing() -> None:
    validated = validate_extraction(
        parsed(), uploader_branch=Branch.YANGON, today=TODAY
    )

    assert validated.fields.branch is Branch.YANGON
    assert validated.fields.date_of_birth == date(1990, 5, 4)
    assert validated.fields.phone_number == "09771234567"
    assert validated.validation.passed is False
    assert validated.validation.missing_fields == [
        "full_name",
        "nrc_number",
        "address",
    ]
    issues = issue_keys(validated.validation)
    assert ("full_name", "human_entry_required", IssueSeverity.WARNING) in issues
    assert ("address", "human_entry_required", IssueSeverity.WARNING) in issues
    assert ("nrc_number", "nrc_letters_required", IssueSeverity.WARNING) in issues
    assert len(validated.validation.issues) == 3


def test_validate_flags_a_form_branch_that_disagrees_with_the_uploader() -> None:
    base = parsed()
    tampered = replace(
        base,
        fields=base.fields.model_copy(update={"branch": Branch.MEIKTILA}),
    )

    validated = validate_extraction(
        tampered, uploader_branch=Branch.YANGON, today=TODAY
    )

    assert validated.fields.branch is Branch.YANGON
    assert ("branch", "branch_mismatch", IssueSeverity.ERROR) in issue_keys(
        validated.validation
    )


def test_validate_passes_with_the_six_required_fields() -> None:
    base = parsed()
    complete = ExtractedFields(
        **{
            **base.fields.model_dump(),
            "full_name": "Aung Aung",
            "nrc_number": "12/ABC(N)123456",
            "address": "No. 12, Meiktila",
        }
    )
    validated = validate_extraction(
        replace(base, fields=complete),
        uploader_branch=Branch.MEIKTILA,
        today=TODAY,
    )

    assert validated.fields.branch is Branch.MEIKTILA
    assert validated.fields.account_type is AccountType.SAVINGS
    assert validated.validation.passed is True
    assert validated.validation.issues == []
    assert validated.validation.missing_fields == []


def test_validate_keeps_invalid_machine_values_and_reports_errors() -> None:
    validated = validate_extraction(
        parsed(
            date_of_birth="2015-01-01",
            phone_number="0977",
            initial_deposit=2_000_000_000,
        ),
        uploader_branch=Branch.MEIKTILA,
        today=TODAY,
    )

    assert validated.fields.date_of_birth == date(2015, 1, 1)
    assert validated.fields.phone_number == "0977"
    assert validated.fields.initial_deposit == 2_000_000_000
    assert validated.validation.passed is False
    issues = issue_keys(validated.validation)
    assert ("date_of_birth", "invalid_date_of_birth", IssueSeverity.ERROR) in issues
    assert ("phone_number", "invalid_phone_number", IssueSeverity.ERROR) in issues
    assert (
        "initial_deposit",
        "initial_deposit_out_of_range",
        IssueSeverity.ERROR,
    ) in issues
    assert "date_of_birth" not in validated.validation.missing_fields
    assert "phone_number" not in validated.validation.missing_fields


def test_validate_flags_typed_nrc_that_disagrees_with_read_digits() -> None:
    base = parsed()
    typed = base.fields.model_copy(update={"nrc_number": "12/ABC(N)999999"})
    validated = validate_extraction(
        replace(base, fields=typed), uploader_branch=Branch.MEIKTILA, today=TODAY
    )

    assert (
        "nrc_number",
        "nrc_digits_mismatch",
        IssueSeverity.ERROR,
    ) in issue_keys(validated.validation)


def test_validate_rejects_malformed_typed_nrc_without_digit_mismatch() -> None:
    base = parsed()
    typed = base.fields.model_copy(update={"nrc_number": "12345"})
    validated = validate_extraction(
        replace(base, fields=typed), uploader_branch=Branch.MEIKTILA, today=TODAY
    )

    issues = issue_keys(validated.validation)
    assert ("nrc_number", "invalid_nrc_number", IssueSeverity.ERROR) in issues
    assert ("nrc_number", "nrc_digits_mismatch", IssueSeverity.ERROR) not in issues


def test_validate_checks_nrc_digit_group_formats() -> None:
    payload = make_engine_result(nrc_digits={"township": "123", "serial": "12345"})
    validated = validate_extraction(
        parse_engine_result(payload),
        uploader_branch=Branch.MEIKTILA,
        today=TODAY,
    )

    issues = issue_keys(validated.validation)
    assert ("nrc_number", "invalid_nrc_township", IssueSeverity.ERROR) in issues
    assert ("nrc_number", "invalid_nrc_serial", IssueSeverity.ERROR) in issues


def test_validate_reports_missing_and_incomplete_nrc_digits() -> None:
    both_missing = parse_engine_result(
        make_engine_result(nrc_digits={"township": None, "serial": None})
    )
    partial = parse_engine_result(
        make_engine_result(nrc_digits={"township": None, "serial": "123456"})
    )

    missing_report = validate_extraction(
        both_missing, uploader_branch=Branch.MEIKTILA, today=TODAY
    ).validation
    partial_report = validate_extraction(
        partial, uploader_branch=Branch.MEIKTILA, today=TODAY
    ).validation

    assert ("nrc_number", "nrc_digits_missing", IssueSeverity.WARNING) in issue_keys(
        missing_report
    )
    assert (
        "nrc_number",
        "nrc_digits_incomplete",
        IssueSeverity.WARNING,
    ) in issue_keys(partial_report)


def test_validate_maps_engine_warnings_to_stable_issues() -> None:
    payload = make_engine_result(
        warnings=[
            "page_frame_not_detected",
            "digit_gap:phone_number",
            "digit_count_below_minimum:nrc_township",
            "engine_specific_note",
        ]
    )
    report = validate_extraction(
        parse_engine_result(payload),
        uploader_branch=Branch.MEIKTILA,
        today=TODAY,
    ).validation

    issues = issue_keys(report)
    assert (None, "page_frame_not_detected", IssueSeverity.ERROR) in issues
    assert ("phone_number", "digit_gap", IssueSeverity.WARNING) in issues
    assert (
        "nrc_number",
        "digit_count_below_minimum",
        IssueSeverity.WARNING,
    ) in issues
    assert (None, "engine_warning", IssueSeverity.WARNING) in issues


def test_validate_treats_unreliable_page_orientation_as_an_error() -> None:
    for warning in ("page_orientation_suspect", "page_orientation_unverified"):
        report = validate_extraction(
            parse_engine_result(make_engine_result(warnings=[warning])),
            uploader_branch=Branch.MEIKTILA,
            today=TODAY,
        ).validation

        assert (None, warning, IssueSeverity.ERROR) in issue_keys(report)
        assert report.passed is False


def test_validate_maps_low_confidence_digit_warnings_to_stable_issues() -> None:
    payload = make_engine_result(
        warnings=[
            "digit_low_confidence:nrc_township",
            "digit_low_confidence:nrc_serial",
            "digit_low_confidence:phone_number",
        ]
    )
    report = validate_extraction(
        parse_engine_result(payload),
        uploader_branch=Branch.MEIKTILA,
        today=TODAY,
    ).validation

    issues = issue_keys(report)
    assert ("nrc_number", "low_confidence_read", IssueSeverity.WARNING) in issues
    assert ("phone_number", "low_confidence_read", IssueSeverity.WARNING) in issues
    low_nrc = [
        issue
        for issue in report.issues
        if issue.field == "nrc_number" and issue.code == "low_confidence_read"
    ]
    assert len(low_nrc) == 1


def test_validate_flags_low_field_confidence_even_without_engine_warning() -> None:
    payload = make_engine_result(
        confidence={
            "date_of_birth": 0.75,
            "phone_number": 0.74,
            "account_type": 0.5,
            "initial_deposit": 0.9,
            "nrc_number": 0.6,
        }
    )
    report = validate_extraction(
        parse_engine_result(payload),
        uploader_branch=Branch.MEIKTILA,
        today=TODAY,
    ).validation

    issues = issue_keys(report)
    assert ("phone_number", "low_confidence_read", IssueSeverity.WARNING) in issues
    assert ("account_type", "low_confidence_read", IssueSeverity.WARNING) in issues
    assert ("nrc_number", "low_confidence_read", IssueSeverity.WARNING) in issues
    assert ("date_of_birth", "low_confidence_read", IssueSeverity.WARNING) not in issues
    assert ("initial_deposit", "low_confidence_read", IssueSeverity.WARNING) not in issues
    assert report.passed is False


def test_validate_ignores_confidence_for_absent_or_empty_nrc_digits() -> None:
    no_phone = make_engine_result(
        fields={"phone_number": None},
        confidence={"phone_number": 0.4, "nrc_number": 0.4},
        nrc_digits={"township": None, "serial": None},
    )
    report = validate_extraction(
        parse_engine_result(no_phone),
        uploader_branch=Branch.MEIKTILA,
        today=TODAY,
    ).validation
    issues = issue_keys(report)
    assert ("phone_number", "low_confidence_read", IssueSeverity.WARNING) not in issues
    assert ("nrc_number", "low_confidence_read", IssueSeverity.WARNING) not in issues
    assert ("nrc_number", "nrc_digits_missing", IssueSeverity.WARNING) in issues


def test_validate_does_not_duplicate_an_engine_failure_warning() -> None:
    no_dob = make_engine_result(
        fields={"date_of_birth": None}, warnings=["date_of_birth_invalid"]
    )
    no_account = make_engine_result(
        fields={"account_type": None}, warnings=["account_type_ambiguous"]
    )

    dob_report = validate_extraction(
        parse_engine_result(no_dob), uploader_branch=Branch.MEIKTILA, today=TODAY
    ).validation
    account_report = validate_extraction(
        parse_engine_result(no_account), uploader_branch=Branch.MEIKTILA, today=TODAY
    ).validation

    dob_issues = issue_keys(dob_report)
    assert ("date_of_birth", "date_of_birth_invalid", IssueSeverity.ERROR) in dob_issues
    assert ("date_of_birth", "not_recognized", IssueSeverity.WARNING) not in dob_issues
    assert "date_of_birth" in dob_report.missing_fields

    account_issues = issue_keys(account_report)
    assert ("account_type", "account_type_ambiguous", IssueSeverity.ERROR) in account_issues
    assert ("account_type", "not_recognized", IssueSeverity.WARNING) not in account_issues
    assert "account_type" in account_report.missing_fields


def test_validate_reports_missing_machine_fields_as_warnings() -> None:
    report = validate_extraction(
        parsed(
            date_of_birth=None,
            phone_number=None,
            account_type=None,
            initial_deposit=None,
        ),
        uploader_branch=Branch.MEIKTILA,
        today=TODAY,
    ).validation

    assert report.passed is False
    assert set(report.missing_fields) >= {
        "date_of_birth",
        "phone_number",
        "account_type",
    }
    for field in ("date_of_birth", "phone_number", "account_type"):
        assert (field, "not_recognized", IssueSeverity.WARNING) in issue_keys(report)
    # D48: initial_deposit is optional on the real form, so absence is not missing.
    assert "initial_deposit" not in report.missing_fields


def test_validate_treats_blank_human_fields_as_missing_and_invalid() -> None:
    base = parsed()
    blank = base.fields.model_copy(update={"full_name": "   ", "address": ""})
    validated = validate_extraction(
        replace(base, fields=blank),
        uploader_branch=Branch.MEIKTILA,
        today=TODAY,
    )

    issues = issue_keys(validated.validation)
    assert ("full_name", "invalid_full_name", IssueSeverity.ERROR) in issues
    assert ("address", "invalid_address", IssueSeverity.ERROR) in issues
    assert "full_name" in validated.validation.missing_fields
    assert "address" in validated.validation.missing_fields


# ------------------------------------------------------------ D51 handwriting


def test_parse_accepts_handwriting_suggestion_with_matching_warning() -> None:
    payload = make_engine_result(
        template_version="v2-mcb-2026",
        fields={"full_name": "Aung Aung"},
        confidence={"full_name": 0.88},
        warnings=["handwriting_suggested:full_name"],
    )
    result = parse_engine_result(payload)

    assert result.fields.full_name == "Aung Aung"
    assert result.confidence.full_name == 0.88


def test_parse_rejects_handwriting_value_without_the_warning() -> None:
    payload = make_engine_result(
        template_version="v2-mcb-2026",
        fields={"full_name": "Aung Aung"},
        confidence={"full_name": 0.88},
    )
    with pytest.raises(EngineContractError):
        parse_engine_result(payload)


def test_parse_rejects_handwriting_for_excluded_manual_field() -> None:
    payload = make_engine_result(
        template_version="v2-mcb-2026",
        fields={"phone_number": "09771234567"},
        confidence={"phone_number": 0.88},
        warnings=["handwriting_suggested:phone_number"],
    )
    with pytest.raises(EngineContractError):
        parse_engine_result(payload)


def test_validate_handwriting_adds_verification_and_low_confidence_warnings() -> None:
    payload = make_engine_result(
        template_version="v2-mcb-2026",
        fields={"full_name": "Aung Aung"},
        confidence={"full_name": 0.5},
        warnings=["handwriting_suggested:full_name"],
    )
    report = validate_extraction(
        parse_engine_result(payload),
        uploader_branch=Branch.MEIKTILA,
        today=TODAY,
    ).validation
    issues = issue_keys(report)

    assert ("full_name", "handwriting_suggested", IssueSeverity.WARNING) in issues
    assert ("full_name", "human_verification_required", IssueSeverity.WARNING) in issues
    assert ("full_name", "low_confidence_read", IssueSeverity.WARNING) in issues
    assert "full_name" not in report.missing_fields


def test_validate_handwriting_high_confidence_has_no_low_confidence_warning() -> None:
    payload = make_engine_result(
        template_version="v2-mcb-2026",
        fields={"full_name": "Aung Aung"},
        confidence={"full_name": 0.91},
        warnings=["handwriting_suggested:full_name"],
    )
    report = validate_extraction(
        parse_engine_result(payload), uploader_branch=Branch.MEIKTILA, today=TODAY
    ).validation
    issues = issue_keys(report)

    assert ("full_name", "handwriting_suggested", IssueSeverity.WARNING) in issues
    assert ("full_name", "human_verification_required", IssueSeverity.WARNING) in issues
    assert ("full_name", "low_confidence_read", IssueSeverity.WARNING) not in issues
