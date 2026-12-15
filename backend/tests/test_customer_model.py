"""Format-level validation of the eight §6.1 fields. No network, no database."""

from datetime import date, timedelta

import pytest
from pydantic import ValidationError

from app.models.customer import CustomerFields
from app.models.enums import AccountType, Branch

TODAY = date.today()


def valid_payload() -> dict[str, object]:
    return {
        "full_name": "Aung Aung",
        "nrc_number": "12/ABC(N)123456",
        "date_of_birth": TODAY - timedelta(days=365 * 30),
        "phone_number": "09771234567",
        "address": "No. 12, Meiktila",
        "branch": Branch.MEIKTILA,
        "account_type": AccountType.SAVINGS,
        "initial_deposit": 50_000,
    }


def test_valid_record_is_accepted() -> None:
    fields = CustomerFields(**valid_payload())

    assert fields.branch is Branch.MEIKTILA
    assert fields.account_type is AccountType.SAVINGS
    assert fields.initial_deposit == 50_000


def test_exactly_eight_fields_are_stored() -> None:
    assert set(CustomerFields.model_fields) == {
        "full_name",
        "nrc_number",
        "date_of_birth",
        "phone_number",
        "address",
        "branch",
        "account_type",
        "initial_deposit",
    }


def test_unknown_field_is_rejected() -> None:
    payload = valid_payload() | {"email": "a@b.c"}

    with pytest.raises(ValidationError):
        CustomerFields(**payload)


@pytest.mark.parametrize("nrc", ["12345", "12/ABC(N)12345", "ABC(N)123456", "12/ABC-N-123456"])
def test_malformed_nrc_is_rejected(nrc: str) -> None:
    with pytest.raises(ValidationError):
        CustomerFields(**(valid_payload() | {"nrc_number": nrc}))


@pytest.mark.parametrize("phone", ["12345", "0977123", "099712345678", "+9512345678"])
def test_malformed_phone_is_rejected(phone: str) -> None:
    with pytest.raises(ValidationError):
        CustomerFields(**(valid_payload() | {"phone_number": phone}))


def test_international_phone_form_is_accepted() -> None:
    fields = CustomerFields(**(valid_payload() | {"phone_number": "+959771234567"}))

    assert fields.phone_number.startswith("+959")


def test_future_date_of_birth_is_rejected() -> None:
    with pytest.raises(ValidationError):
        CustomerFields(**(valid_payload() | {"date_of_birth": TODAY + timedelta(days=1)}))


def test_minor_is_rejected() -> None:
    with pytest.raises(ValidationError):
        CustomerFields(**(valid_payload() | {"date_of_birth": TODAY - timedelta(days=365 * 15)}))


def test_negative_deposit_is_rejected() -> None:
    with pytest.raises(ValidationError):
        CustomerFields(**(valid_payload() | {"initial_deposit": -1}))


def test_fractional_kyat_is_rejected() -> None:
    with pytest.raises(ValidationError):
        CustomerFields(**(valid_payload() | {"initial_deposit": 1000.5}))


def test_unknown_branch_is_rejected() -> None:
    with pytest.raises(ValidationError):
        CustomerFields(**(valid_payload() | {"branch": "Bago"}))


def test_free_text_is_trimmed() -> None:
    fields = CustomerFields(**(valid_payload() | {"full_name": "  Aung Aung  "}))

    assert fields.full_name == "Aung Aung"
