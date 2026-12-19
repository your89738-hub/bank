"""Customer records (§6.1, D10, D48) with decryption and masking (§4.3, D34).

Read paths only in Phase 4: records are created by the verification workflow in Phase 8.
All 45 M CB fields are stored, but only the 32 PII/customer-data string/date fields are
encrypted at rest; branch, enums and the deposit aggregate stay queryable plaintext. PII
is decrypted for the response and then masked when the viewer is not the creator, so
neither ciphertext nor unnecessary plaintext reaches the browser.
"""

from __future__ import annotations

import re
import secrets
from datetime import UTC, date, datetime
from typing import Any

from bson import ObjectId
from bson.errors import InvalidId
from pydantic import BaseModel, ConfigDict
from pymongo.asynchronous.database import AsyncDatabase
from pymongo.errors import DuplicateKeyError

from app.core.crypto import get_cipher, is_encrypted
from app.core.masking import (
    mask_address,
    mask_name,
    mask_nrc,
    mask_phone,
    mask_text,
)
from app.models.customer import CustomerFields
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
    RecordStatus,
    SourceOfIncome,
)
from app.models.fields import ENCRYPTED_FIELDS, FIELD_ORDER, MASK_KINDS
from app.services.users import UserPublic

CUSTOMERS = "customers"

# Same Crockford-style alphabet as form IDs: no I, L, O or U.
_ID_ALPHABET = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"
_MASKERS = {
    "name": mask_name,
    "nrc": mask_nrc,
    "phone": mask_phone,
    "address": mask_address,
    "text": mask_text,
}


class CustomerExistsError(Exception):
    """A live customer record already exists for this form."""


def new_customer_id(now: datetime | None = None, *, length: int = 6) -> str:
    """`CUS-<year>-<6 chars>`, e.g. CUS-2026-7K4Q2M."""
    year = (now or datetime.now(UTC)).year
    body = "".join(secrets.choice(_ID_ALPHABET) for _ in range(length))
    return f"CUS-{year}-{body}"


class CustomerRow(BaseModel):
    """One row of the customer table with all 45 M CB fields (D48).

    `masked` tells the UI it is not showing the real values. Masked values are strings
    too, so extended dates are typed as `date | str` to allow a masked list value.
    """

    model_config = ConfigDict(extra="forbid")

    id: str
    customer_id: str
    form_id: str
    full_name: str
    nrc_number: str
    date_of_birth: date
    phone_number: str
    address: str
    branch: Branch
    account_type: AccountType
    initial_deposit: int | None = None
    form_date: date | str | None = None
    currency: Currency | None = None
    product_name: str | None = None
    account_type_2: AccountType | None = None
    account_type_3: AccountType | None = None
    father_name: str | None = None
    gender: Gender | None = None
    marital_status: MaritalStatus | None = None
    nationality: Nationality | None = None
    email: str | None = None
    passport_number: str | None = None
    passport_expiry_place: str | None = None
    visa_expiry_date: str | None = None
    education: Education | None = None
    permanent_address: str | None = None
    occupation: Occupation | None = None
    sector: str | None = None
    company_name: str | None = None
    designation: str | None = None
    source_of_income: SourceOfIncome | None = None
    estimated_annual_income: EstimatedAnnualIncome | None = None
    minor_name: str | None = None
    minor_nrc: str | None = None
    minor_date_of_birth: date | str | None = None
    minor_relationship: str | None = None
    nominee_name: str | None = None
    nominee_account_number: str | None = None
    nominee_nrc: str | None = None
    nominee_mobile: str | None = None
    nominee_address: str | None = None
    nominee_relationship: str | None = None
    introducer_name: str | None = None
    introducer_nrc: str | None = None
    introducer_account_number: str | None = None
    introducer_2_name: str | None = None
    introducer_2_nrc: str | None = None
    introducer_2_account_number: str | None = None
    status: RecordStatus
    created_by: str
    created_at: datetime
    masked: bool


class ApprovedCustomer(BaseModel):
    """Decrypted approved record handed to the RPA worker (D42).

    This model never appears in an API response. It exists only at the internal boundary
    between `CustomerRepository`, the queue/worker service and the bank-portal adapter.
    `initial_deposit` is optional because the real M CB form has no deposit field (D48).
    """

    model_config = ConfigDict(extra="forbid")

    customer_id: str
    form_id: str
    owner_id: str
    full_name: str
    nrc_number: str
    date_of_birth: date
    phone_number: str
    address: str
    branch: Branch
    account_type: AccountType
    initial_deposit: int | None = None


def encrypt_customer_fields(fields: dict[str, Any]) -> dict[str, Any]:
    """Encrypt the sensitive values before insert; field names are bound as AAD."""
    cipher = get_cipher()
    encrypted = dict(fields)
    for field in ENCRYPTED_FIELDS:
        value = encrypted.get(field)
        if isinstance(value, str):
            encrypted[field] = cipher.encrypt(field, value)
    return encrypted


def decrypt_customer_fields(fields: dict[str, Any]) -> dict[str, Any]:
    """Reverse `encrypt_customer_fields`; plaintext legacy values pass through."""
    cipher = get_cipher()
    decrypted = dict(fields)
    for field in ENCRYPTED_FIELDS:
        value = decrypted.get(field)
        if is_encrypted(value):
            decrypted[field] = cipher.decrypt(field, value)
    return decrypted


def _decrypt(document: dict) -> dict:
    return decrypt_customer_fields(document)


def _masked_copy(document: dict) -> dict:
    masked = dict(document)
    for field, kind in MASK_KINDS.items():
        value = masked.get(field)
        if value is None:
            continue
        masker = _MASKERS[kind]
        masked[field] = masker(str(value))
    return masked


def _as_date(value: Any) -> date:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    return datetime.fromisoformat(str(value)).date()


def _display_extended_date(value: Any) -> date | str | None:
    if value is None:
        return None
    try:
        return _as_date(value)
    except (TypeError, ValueError):
        # A masked list value such as "20***" is not an ISO date.
        return str(value)


class CustomerRepository:
    def __init__(self, database: AsyncDatabase) -> None:
        self._collection = database[CUSTOMERS]

    def _scope(self, viewer: UserPublic) -> dict:
        """Admins see every live record; a General User sees only their own (D11)."""
        scope: dict = {"deleted_at": None}
        if not viewer.is_admin:
            scope["created_by"] = viewer.id
        return scope

    def _to_row(
        self, document: dict, viewer: UserPublic, *, reveal: bool
    ) -> CustomerRow:
        """`reveal` is set for a single record; a list always masks rows the viewer did
        not create, because a table shows many people's details at once (§4.3, D35)."""
        decrypted = _decrypt(document)
        is_owner = decrypted.get("created_by") == viewer.id
        masked = not (reveal or is_owner)
        shown = _masked_copy(decrypted) if masked else decrypted
        values: dict[str, Any] = {}
        for field in FIELD_ORDER:
            value = shown.get(field)
            if field == "date_of_birth":
                value = _as_date(decrypted["date_of_birth"])
            elif field in {"form_date", "minor_date_of_birth"}:
                value = _display_extended_date(value)
            values[field] = value
        if values.get("initial_deposit") is not None:
            values["initial_deposit"] = int(values["initial_deposit"])
        return CustomerRow(
            id=str(decrypted["_id"]),
            customer_id=decrypted["customer_id"],
            form_id=decrypted["form_id"],
            **values,
            status=decrypted.get("status", RecordStatus.APPROVED),
            created_by=decrypted["created_by"],
            created_at=decrypted["created_at"],
            masked=masked,
        )

    async def list_rows(
        self,
        viewer: UserPublic,
        *,
        search: str | None = None,
        branch: Branch | None = None,
        status: RecordStatus | None = None,
        page: int = 1,
        limit: int = 20,
    ) -> tuple[list[CustomerRow], int]:
        query = self._scope(viewer)
        if branch is not None:
            query["branch"] = branch.value
        if status is not None:
            query["status"] = status.value
        if search:
            # Names are encrypted, so the box matches the identifiers we can query.
            escaped = re.escape(search.strip())
            query["$or"] = [
                {"customer_id": {"$regex": escaped, "$options": "i"}},
                {"form_id": {"$regex": escaped, "$options": "i"}},
            ]

        total = await self._collection.count_documents(query)
        cursor = (
            self._collection.find(query)
            .sort("created_at", -1)
            .skip(max(0, (page - 1) * limit))
            .limit(limit)
        )
        documents = await cursor.to_list(length=limit)
        return [self._to_row(document, viewer, reveal=False) for document in documents], total

    async def get_row(self, viewer: UserPublic, record_id: str) -> CustomerRow | None:
        try:
            object_id = ObjectId(record_id)
        except (InvalidId, TypeError):
            return None
        document = await self._collection.find_one(
            {**self._scope(viewer), "_id": object_id}
        )
        return (
            None if document is None else self._to_row(document, viewer, reveal=True)
        )

    async def soft_delete(self, viewer: UserPublic, record_id: str) -> bool:
        try:
            object_id = ObjectId(record_id)
        except (InvalidId, TypeError):
            return False
        result = await self._collection.update_one(
            {**self._scope(viewer), "_id": object_id},
            {"$set": {"deleted_at": datetime.now(UTC), "updated_at": datetime.now(UTC)}},
        )
        return result.matched_count == 1

    async def create_verified(
        self, *, viewer: UserPublic, form_id: str, fields: CustomerFields
    ) -> CustomerRow:
        """Insert the approved 45-field record with PII values encrypted.

        `uq_form_id` guarantees one live customer per form; a duplicate raises
        `CustomerExistsError` so the service can turn it into a 409 without a second row.
        """
        now = datetime.now(UTC)
        payload = encrypt_customer_fields(fields.model_dump(mode="json"))
        for _ in range(5):
            document: dict[str, Any] = {
                "customer_id": new_customer_id(now),
                "form_id": form_id,
                **payload,
                "status": RecordStatus.APPROVED.value,
                "created_by": viewer.id,
                "created_at": now,
                "updated_at": now,
                "deleted_at": None,
            }
            try:
                result = await self._collection.insert_one(document)
            except DuplicateKeyError:
                existing = await self._collection.find_one(
                    {"form_id": form_id, "deleted_at": None}
                )
                if existing is not None:
                    raise CustomerExistsError(form_id) from None
                # A `customer_id` collision is astronomically unlikely; try a fresh id.
                continue
            return self._to_row(
                {**document, "_id": result.inserted_id}, viewer, reveal=True
            )
        raise RuntimeError("could not allocate a customer id")

    def _to_approved(self, document: dict) -> ApprovedCustomer:
        decrypted = _decrypt(document)
        fields = CustomerFields.model_validate(
            {
                key: decrypted[key]
                for key in CustomerFields.model_fields
                if key in decrypted
            }
        )
        return ApprovedCustomer(
            customer_id=decrypted["customer_id"],
            form_id=decrypted["form_id"],
            owner_id=decrypted["created_by"],
            full_name=fields.full_name,
            nrc_number=fields.nrc_number,
            date_of_birth=fields.date_of_birth,
            phone_number=fields.phone_number,
            address=fields.address,
            branch=fields.branch,
            account_type=fields.account_type,
            initial_deposit=fields.initial_deposit,
        )

    async def list_approved_for_rpa(self, *, limit: int = 1000) -> list[ApprovedCustomer]:
        """Live approved records, decrypted for the internal RPA worker only.

        Drafts and rejected records are excluded in the query, so a caller can never see
        unverified data through this method (A8, D42).
        """
        cursor = (
            self._collection.find(
                {
                    "deleted_at": None,
                    "status": RecordStatus.APPROVED.value,
                }
            )
            .sort("created_at", 1)
            .limit(limit)
        )
        documents = await cursor.to_list(length=limit)
        return [self._to_approved(document) for document in documents]

    async def get_approved_for_rpa(self, customer_id: str) -> ApprovedCustomer | None:
        """Return one live approved record for execution; draft/rejected/deleted = None."""
        document = await self._collection.find_one(
            {
                "customer_id": customer_id,
                "deleted_at": None,
                "status": RecordStatus.APPROVED.value,
            }
        )
        return None if document is None else self._to_approved(document)

    async def count(self, viewer: UserPublic, *, status: RecordStatus | None = None) -> int:
        query = self._scope(viewer)
        if status is not None:
            query["status"] = status.value
        return await self._collection.count_documents(query)

    async def count_created_since(self, viewer: UserPublic, moment: datetime) -> int:
        query = {**self._scope(viewer), "created_at": {"$gte": moment}}
        return await self._collection.count_documents(query)

    async def count_by_branch(self, viewer: UserPublic) -> list[tuple[str, int]]:
        cursor = await self._collection.aggregate(
            [
                {"$match": self._scope(viewer)},
                {"$group": {"_id": "$branch", "n": {"$sum": 1}}},
                {"$sort": {"n": -1}},
            ]
        )
        return [(row["_id"], int(row["n"])) async for row in cursor]


__all__ = [
    "CUSTOMERS",
    "ENCRYPTED_FIELDS",
    "ApprovedCustomer",
    "CustomerExistsError",
    "CustomerRepository",
    "CustomerRow",
    "decrypt_customer_fields",
    "encrypt_customer_fields",
    "new_customer_id",
]
