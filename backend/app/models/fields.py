"""Shared M CB form field contract (D10, extended by D48).

Both `customers` and `extracted_data` use the same ordered 45 keys. Keeping the
vocabulary, labels and privacy classification here gives the models, services,
reports and re-encryption script one source of truth.
"""

from __future__ import annotations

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
FIELD_KEYS = FIELD_ORDER
EXTENDED_FIELDS = FIELD_ORDER[8:]

FIELD_LABELS = {
    "full_name": "Full name",
    "nrc_number": "NRC number",
    "date_of_birth": "Date of birth",
    "phone_number": "Phone number",
    "address": "Address",
    "branch": "Branch",
    "account_type": "Account type",
    "initial_deposit": "Initial deposit",
    "form_date": "Form date",
    "currency": "Currency",
    "product_name": "Product name",
    "account_type_2": "Account type 2",
    "account_type_3": "Account type 3",
    "father_name": "Father's name",
    "gender": "Gender",
    "marital_status": "Marital status",
    "nationality": "Nationality",
    "email": "E-mail address",
    "passport_number": "Passport number",
    "passport_expiry_place": "Passport expiry date/place",
    "visa_expiry_date": "Visa expiry date",
    "education": "Education",
    "permanent_address": "Permanent address",
    "occupation": "Occupation",
    "sector": "Sector",
    "company_name": "Company/organization name",
    "designation": "Designation",
    "source_of_income": "Source of income",
    "estimated_annual_income": "Estimated annual income",
    "minor_name": "Minor name",
    "minor_nrc": "Minor NRC",
    "minor_date_of_birth": "Minor date of birth",
    "minor_relationship": "Minor relationship",
    "nominee_name": "Nominee name",
    "nominee_account_number": "Nominee account number",
    "nominee_nrc": "Nominee NRC",
    "nominee_mobile": "Nominee mobile",
    "nominee_address": "Nominee address",
    "nominee_relationship": "Nominee relationship",
    "introducer_name": "Introducer name",
    "introducer_nrc": "Introducer NRC",
    "introducer_account_number": "Introducer account number",
    "introducer_2_name": "Introducer 2 name",
    "introducer_2_nrc": "Introducer 2 NRC",
    "introducer_2_account_number": "Introducer 2 account number",
}

# Machine-read on the real M CB template (D48). Phone number and initial deposit
# are only machine-capable on the legacy provisional template.
MACHINE_FIELDS = (
    "date_of_birth",
    "form_date",
    "account_type",
    "account_type_2",
    "account_type_3",
    "currency",
    "gender",
    "marital_status",
    "nationality",
    "education",
    "occupation",
    "source_of_income",
    "estimated_annual_income",
    "minor_date_of_birth",
)
PROVISIONAL_TEMPLATE_VERSION = "v1-provisional"
PROVISIONAL_MACHINE_FIELDS = ("phone_number", "initial_deposit")

# D51: selected free-text fields may receive a local Burmese handwriting suggestion.
# NRC, phone, e-mail, passport/account numbers and other digit/enum fields stay
# excluded because they have format rules or are machine-read as digits/checkboxes.
HANDWRITING_FIELDS = (
    "full_name",
    "address",
    "father_name",
    "product_name",
    "permanent_address",
    "sector",
    "company_name",
    "designation",
    "minor_name",
    "minor_relationship",
    "nominee_name",
    "nominee_address",
    "nominee_relationship",
    "introducer_name",
    "introducer_2_name",
)
CONFIDENCE_FIELDS = frozenset(MACHINE_FIELDS) | frozenset(PROVISIONAL_MACHINE_FIELDS) | {
    "nrc_number"
}

PASSING_REQUIRED_FIELDS = (
    "full_name",
    "nrc_number",
    "date_of_birth",
    "phone_number",
    "address",
    "account_type",
)
DATE_FIELDS = ("date_of_birth", "form_date", "minor_date_of_birth")
ENUM_FIELDS = (
    "account_type",
    "account_type_2",
    "account_type_3",
    "currency",
    "gender",
    "marital_status",
    "nationality",
    "education",
    "occupation",
    "source_of_income",
    "estimated_annual_income",
)
ACCOUNT_TYPE_FIELDS = ("account_type", "account_type_2", "account_type_3")

ENUM_FIELD_VALUES = {
    "account_type": ("Savings", "Current", "Call"),
    "account_type_2": ("Savings", "Current", "Call"),
    "account_type_3": ("Savings", "Current", "Call"),
    "currency": ("MMK", "FCY"),
    "gender": ("Male", "Female"),
    "marital_status": ("Single", "Married", "Other"),
    "nationality": ("Myanmar", "Other"),
    "education": ("Undergraduate", "Graduate", "Post Graduate", "Other"),
    "occupation": (
        "Employed",
        "Self-employed",
        "Student",
        "Business Person",
        "Retired",
        "Government Service",
        "Dependent/Housewife",
        "Other",
    ),
    "source_of_income": (
        "Salary",
        "Commission",
        "Sale of Asset",
        "Investment",
        "Other",
    ),
    "estimated_annual_income": (
        "<1 Mil",
        "1-5 Mil",
        "5-10 Mil",
        "10-25 Mil",
        "> 25 Mil",
    ),
}

# Non-PII enum/aggregate/owner fields stay readable in the database for queries and
# reports; every other string/date field is encrypted at rest (D48).
NON_ENCRYPTED_FIELDS = frozenset(
    {
        "branch",
        "initial_deposit",
        "account_type",
        "account_type_2",
        "account_type_3",
        "currency",
        "gender",
        "marital_status",
        "nationality",
        "education",
        "occupation",
        "source_of_income",
        "estimated_annual_income",
    }
)
ENCRYPTED_FIELDS = tuple(
    field for field in FIELD_ORDER if field not in NON_ENCRYPTED_FIELDS
)

# How each encrypted field is masked for non-owner list rows. Date of birth keeps
# the original Phase 8 behaviour; all extended PII values are masked (D48).
MASK_KINDS = {
    "full_name": "name",
    "nrc_number": "nrc",
    "phone_number": "phone",
    "address": "address",
    "form_date": "text",
    "product_name": "text",
    "father_name": "name",
    "email": "text",
    "passport_number": "text",
    "passport_expiry_place": "text",
    "visa_expiry_date": "text",
    "permanent_address": "address",
    "sector": "text",
    "company_name": "text",
    "designation": "text",
    "minor_name": "name",
    "minor_nrc": "nrc",
    "minor_date_of_birth": "text",
    "minor_relationship": "text",
    "nominee_name": "name",
    "nominee_account_number": "text",
    "nominee_nrc": "nrc",
    "nominee_mobile": "phone",
    "nominee_address": "address",
    "nominee_relationship": "text",
    "introducer_name": "name",
    "introducer_nrc": "nrc",
    "introducer_account_number": "text",
    "introducer_2_name": "name",
    "introducer_2_nrc": "nrc",
    "introducer_2_account_number": "text",
}


def is_machine_capable(field: str, template_version: str) -> bool:
    if field in MACHINE_FIELDS:
        return True
    return template_version == PROVISIONAL_TEMPLATE_VERSION and field in (
        PROVISIONAL_MACHINE_FIELDS
    )


def is_handwriting_capable(field: str, template_version: str) -> bool:
    """D51: a manual text field that may carry a machine suggestion for human review."""
    del template_version  # the contract applies to both template versions
    return field in HANDWRITING_FIELDS


__all__ = [
    "ACCOUNT_TYPE_FIELDS",
    "CONFIDENCE_FIELDS",
    "DATE_FIELDS",
    "ENCRYPTED_FIELDS",
    "ENUM_FIELDS",
    "ENUM_FIELD_VALUES",
    "EXTENDED_FIELDS",
    "FIELD_KEYS",
    "FIELD_LABELS",
    "FIELD_ORDER",
    "HANDWRITING_FIELDS",
    "MACHINE_FIELDS",
    "MASK_KINDS",
    "NON_ENCRYPTED_FIELDS",
    "PASSING_REQUIRED_FIELDS",
    "PROVISIONAL_MACHINE_FIELDS",
    "PROVISIONAL_TEMPLATE_VERSION",
    "is_handwriting_capable",
    "is_machine_capable",
]
