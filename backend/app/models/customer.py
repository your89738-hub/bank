"""The 45 M CB customer fields of §6.1 (D10, extended by D48).

The same field set is stored twice: `extracted_data` keeps it with per-field confidence,
`customers` keeps the verified values. Free text is never read by the machine (D18); it
is entered or corrected by the user.

Validation here is deliberately *format-level*. Semantic checks that depend on the AI
engine's output (Phase 6) and the verification screen (Phase 8) belong there; Phase 7
owns the cross-field rules.
"""

from __future__ import annotations

import re
from datetime import date, timedelta
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.models.enums import (
    AccountType,
    Branch,
    Currency,
    Education,
    EstimatedAnnualIncome,
    Gender,
    MaritalStatus,
    Nationality,
    Occupation,
    SourceOfIncome,
)

# Myanmar mobile numbers: 09 plus 7–9 digits, or the +959 form.
PHONE_PATTERN = re.compile(r"^(?:09|\+?959)\d{7,9}$")
# NRC: township number / type / (citizenship) / 6 digits, e.g. 12/ABC(N)123456.
# The type and citizenship letters are typed by the user, so any non-space run is accepted.
NRC_PATTERN = re.compile(r"^\d{1,2}/[^\s/()]{1,12}\([^\s/()]{1,4}\)\d{6}$")

MIN_AGE_YEARS = 16
MAX_AGE_YEARS = 120
MAX_DEPOSIT_MMK = 1_000_000_000


def check_nrc(value: str) -> str:
    if not NRC_PATTERN.match(value):
        raise ValueError("NRC must look like 12/ABC(N)123456")
    return value


def check_phone(value: str) -> str:
    if not PHONE_PATTERN.match(value):
        raise ValueError("phone must be 09 followed by 7-9 digits, or +959")
    return value


def check_date_of_birth(value: date, *, today: date | None = None) -> date:
    current = today or date.today()
    if value > current:
        raise ValueError("date of birth cannot be in the future")
    if value > current - timedelta(days=365 * MIN_AGE_YEARS):
        raise ValueError(f"customer must be at least {MIN_AGE_YEARS} years old")
    if value < current - timedelta(days=365 * MAX_AGE_YEARS):
        raise ValueError(f"date of birth cannot be more than {MAX_AGE_YEARS} years ago")
    return value


def check_deposit(value: object) -> object:
    """MMK has no minor unit in practice; reject fractional input early."""
    if isinstance(value, float) and not value.is_integer():
        raise ValueError("initial deposit must be whole kyat")
    return value


class ExtractedFields(BaseModel):
    """The 45 §6.1 keys while a form is still an extraction draft (Phase 7).

    Unlike `CustomerFields`, this shape accepts missing and semantically invalid machine
    reads: `extracted_data` records what the engine read so the step-8 screen can show
    it and the user can correct it. Format and cross-field checks live in the Phase 7
    validation service; only the type/enum boundaries are enforced here.
    """

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    full_name: Annotated[str, Field(max_length=120)] | None = None
    nrc_number: Annotated[str, Field(max_length=40)] | None = None
    date_of_birth: date | None = None
    phone_number: Annotated[str, Field(max_length=15)] | None = None
    address: Annotated[str, Field(max_length=250)] | None = None
    branch: Branch | None = None
    account_type: AccountType | None = None
    initial_deposit: int | None = None
    form_date: date | None = None
    currency: Currency | None = None
    product_name: Annotated[str, Field(max_length=120)] | None = None
    account_type_2: AccountType | None = None
    account_type_3: AccountType | None = None
    father_name: Annotated[str, Field(max_length=120)] | None = None
    gender: Gender | None = None
    marital_status: MaritalStatus | None = None
    nationality: Nationality | None = None
    email: Annotated[str, Field(max_length=254)] | None = None
    passport_number: Annotated[str, Field(max_length=40)] | None = None
    passport_expiry_place: Annotated[str, Field(max_length=120)] | None = None
    visa_expiry_date: Annotated[str, Field(max_length=60)] | None = None
    education: Education | None = None
    permanent_address: Annotated[str, Field(max_length=250)] | None = None
    occupation: Occupation | None = None
    sector: Annotated[str, Field(max_length=120)] | None = None
    company_name: Annotated[str, Field(max_length=120)] | None = None
    designation: Annotated[str, Field(max_length=120)] | None = None
    source_of_income: SourceOfIncome | None = None
    estimated_annual_income: EstimatedAnnualIncome | None = None
    minor_name: Annotated[str, Field(max_length=120)] | None = None
    minor_nrc: Annotated[str, Field(max_length=40)] | None = None
    minor_date_of_birth: date | None = None
    minor_relationship: Annotated[str, Field(max_length=60)] | None = None
    nominee_name: Annotated[str, Field(max_length=120)] | None = None
    nominee_account_number: Annotated[str, Field(max_length=40)] | None = None
    nominee_nrc: Annotated[str, Field(max_length=40)] | None = None
    nominee_mobile: Annotated[str, Field(max_length=20)] | None = None
    nominee_address: Annotated[str, Field(max_length=250)] | None = None
    nominee_relationship: Annotated[str, Field(max_length=60)] | None = None
    introducer_name: Annotated[str, Field(max_length=120)] | None = None
    introducer_nrc: Annotated[str, Field(max_length=40)] | None = None
    introducer_account_number: Annotated[str, Field(max_length=40)] | None = None
    introducer_2_name: Annotated[str, Field(max_length=120)] | None = None
    introducer_2_nrc: Annotated[str, Field(max_length=40)] | None = None
    introducer_2_account_number: Annotated[str, Field(max_length=40)] | None = None


class CustomerFields(BaseModel):
    """Exactly the 45 fields of §6.1 — no more, no less (D48)."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    full_name: Annotated[str, Field(min_length=1, max_length=120)]
    nrc_number: Annotated[str, Field(min_length=3, max_length=40)]
    date_of_birth: date
    phone_number: Annotated[str, Field(min_length=8, max_length=15)]
    address: Annotated[str, Field(min_length=1, max_length=250)]
    branch: Branch
    account_type: AccountType
    initial_deposit: Annotated[int, Field(ge=0, le=MAX_DEPOSIT_MMK)] | None = None
    form_date: date | None = None
    currency: Currency | None = None
    product_name: Annotated[str, Field(max_length=120)] | None = None
    account_type_2: AccountType | None = None
    account_type_3: AccountType | None = None
    father_name: Annotated[str, Field(max_length=120)] | None = None
    gender: Gender | None = None
    marital_status: MaritalStatus | None = None
    nationality: Nationality | None = None
    email: Annotated[str, Field(max_length=254)] | None = None
    passport_number: Annotated[str, Field(max_length=40)] | None = None
    passport_expiry_place: Annotated[str, Field(max_length=120)] | None = None
    visa_expiry_date: Annotated[str, Field(max_length=60)] | None = None
    education: Education | None = None
    permanent_address: Annotated[str, Field(max_length=250)] | None = None
    occupation: Occupation | None = None
    sector: Annotated[str, Field(max_length=120)] | None = None
    company_name: Annotated[str, Field(max_length=120)] | None = None
    designation: Annotated[str, Field(max_length=120)] | None = None
    source_of_income: SourceOfIncome | None = None
    estimated_annual_income: EstimatedAnnualIncome | None = None
    minor_name: Annotated[str, Field(max_length=120)] | None = None
    minor_nrc: Annotated[str, Field(max_length=40)] | None = None
    minor_date_of_birth: date | None = None
    minor_relationship: Annotated[str, Field(max_length=60)] | None = None
    nominee_name: Annotated[str, Field(max_length=120)] | None = None
    nominee_account_number: Annotated[str, Field(max_length=40)] | None = None
    nominee_nrc: Annotated[str, Field(max_length=40)] | None = None
    nominee_mobile: Annotated[str, Field(max_length=20)] | None = None
    nominee_address: Annotated[str, Field(max_length=250)] | None = None
    nominee_relationship: Annotated[str, Field(max_length=60)] | None = None
    introducer_name: Annotated[str, Field(max_length=120)] | None = None
    introducer_nrc: Annotated[str, Field(max_length=40)] | None = None
    introducer_account_number: Annotated[str, Field(max_length=40)] | None = None
    introducer_2_name: Annotated[str, Field(max_length=120)] | None = None
    introducer_2_nrc: Annotated[str, Field(max_length=40)] | None = None
    introducer_2_account_number: Annotated[str, Field(max_length=40)] | None = None

    @field_validator("nrc_number")
    @classmethod
    def _check_nrc(cls, value: str) -> str:
        return check_nrc(value)

    @field_validator("phone_number")
    @classmethod
    def _check_phone(cls, value: str) -> str:
        return check_phone(value)

    @field_validator("date_of_birth")
    @classmethod
    def _check_age(cls, value: date) -> date:
        return check_date_of_birth(value)

    @field_validator("initial_deposit", mode="before")
    @classmethod
    def _whole_kyat(cls, value: object) -> object:
        return check_deposit(value)


class FieldConfidence(BaseModel):
    """Per-field confidence from §5 step 7. Absent keys mean "not machine-read" (D18)."""

    model_config = ConfigDict(extra="forbid")

    full_name: float | None = Field(default=None, ge=0.0, le=1.0)
    nrc_number: float | None = Field(default=None, ge=0.0, le=1.0)
    date_of_birth: float | None = Field(default=None, ge=0.0, le=1.0)
    phone_number: float | None = Field(default=None, ge=0.0, le=1.0)
    address: float | None = Field(default=None, ge=0.0, le=1.0)
    branch: float | None = Field(default=None, ge=0.0, le=1.0)
    account_type: float | None = Field(default=None, ge=0.0, le=1.0)
    initial_deposit: float | None = Field(default=None, ge=0.0, le=1.0)
    form_date: float | None = Field(default=None, ge=0.0, le=1.0)
    currency: float | None = Field(default=None, ge=0.0, le=1.0)
    product_name: float | None = Field(default=None, ge=0.0, le=1.0)
    account_type_2: float | None = Field(default=None, ge=0.0, le=1.0)
    account_type_3: float | None = Field(default=None, ge=0.0, le=1.0)
    father_name: float | None = Field(default=None, ge=0.0, le=1.0)
    gender: float | None = Field(default=None, ge=0.0, le=1.0)
    marital_status: float | None = Field(default=None, ge=0.0, le=1.0)
    nationality: float | None = Field(default=None, ge=0.0, le=1.0)
    email: float | None = Field(default=None, ge=0.0, le=1.0)
    passport_number: float | None = Field(default=None, ge=0.0, le=1.0)
    passport_expiry_place: float | None = Field(default=None, ge=0.0, le=1.0)
    visa_expiry_date: float | None = Field(default=None, ge=0.0, le=1.0)
    education: float | None = Field(default=None, ge=0.0, le=1.0)
    permanent_address: float | None = Field(default=None, ge=0.0, le=1.0)
    occupation: float | None = Field(default=None, ge=0.0, le=1.0)
    sector: float | None = Field(default=None, ge=0.0, le=1.0)
    company_name: float | None = Field(default=None, ge=0.0, le=1.0)
    designation: float | None = Field(default=None, ge=0.0, le=1.0)
    source_of_income: float | None = Field(default=None, ge=0.0, le=1.0)
    estimated_annual_income: float | None = Field(default=None, ge=0.0, le=1.0)
    minor_name: float | None = Field(default=None, ge=0.0, le=1.0)
    minor_nrc: float | None = Field(default=None, ge=0.0, le=1.0)
    minor_date_of_birth: float | None = Field(default=None, ge=0.0, le=1.0)
    minor_relationship: float | None = Field(default=None, ge=0.0, le=1.0)
    nominee_name: float | None = Field(default=None, ge=0.0, le=1.0)
    nominee_account_number: float | None = Field(default=None, ge=0.0, le=1.0)
    nominee_nrc: float | None = Field(default=None, ge=0.0, le=1.0)
    nominee_mobile: float | None = Field(default=None, ge=0.0, le=1.0)
    nominee_address: float | None = Field(default=None, ge=0.0, le=1.0)
    nominee_relationship: float | None = Field(default=None, ge=0.0, le=1.0)
    introducer_name: float | None = Field(default=None, ge=0.0, le=1.0)
    introducer_nrc: float | None = Field(default=None, ge=0.0, le=1.0)
    introducer_account_number: float | None = Field(default=None, ge=0.0, le=1.0)
    introducer_2_name: float | None = Field(default=None, ge=0.0, le=1.0)
    introducer_2_nrc: float | None = Field(default=None, ge=0.0, le=1.0)
    introducer_2_account_number: float | None = Field(default=None, ge=0.0, le=1.0)
