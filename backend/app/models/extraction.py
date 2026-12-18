"""Extraction-draft shapes for Phase 7 (§5 steps 5–7).

The engine returns the 45 §6.1 field keys plus per-field confidence, the NRC digit
groups and explicit warnings (D39, extended by D48). The backend assembles the uploader's
branch (D13), runs Python validation (step 6) and stores the result in `extracted_data`
without approving anything — human verification is step 8 (Phase 8).
"""

from __future__ import annotations

from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field

from app.models.enums import IssueSeverity
from app.models.fields import FIELD_ORDER

FIELD_KEYS = FIELD_ORDER


class NrcDigits(BaseModel):
    """The machine-read digit groups of the NRC; letters are typed by the user (D18)."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    township: Annotated[str, Field(max_length=12)] | None = None
    serial: Annotated[str, Field(max_length=12)] | None = None


class ValidationIssue(BaseModel):
    """One finding from step 6. Codes are stable identifiers for the UI and audit."""

    model_config = ConfigDict(extra="forbid")

    field: str | None = None
    code: str = Field(min_length=1, max_length=80)
    message: str = Field(min_length=1, max_length=300)
    severity: IssueSeverity = IssueSeverity.WARNING


class ValidationReport(BaseModel):
    """Result of the Phase 7 validation step.

    `passed` is true only when the required D48 fields are present and no error-level
    issue remains (`full_name`, `nrc_number`, `phone_number`, `address`,
    `date_of_birth`, `account_type`; `branch` is assembled). Right after extraction that
    is normally false because free-text fields are entered at step 8 (D18);
    `missing_fields` says what is still absent.
    """

    model_config = ConfigDict(extra="forbid")

    passed: bool = True
    issues: list[ValidationIssue] = Field(default_factory=list)
    missing_fields: list[str] = Field(default_factory=list)


__all__ = [
    "FIELD_KEYS",
    "NrcDigits",
    "ValidationIssue",
    "ValidationReport",
]
