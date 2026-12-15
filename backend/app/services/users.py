"""User accounts: the only place that reads `users` (D22, §4).

The repository keeps the password hash inside the process and hands out `UserPublic`
for anything that leaves the backend. Callers never see `password_hash` by accident.
"""

from __future__ import annotations

from datetime import UTC, datetime

from bson import ObjectId
from bson.errors import InvalidId
from pydantic import BaseModel, ConfigDict, EmailStr
from pymongo import ReturnDocument
from pymongo.asynchronous.database import AsyncDatabase

from app.models.enums import Branch, UserRole

USERS = "users"


class UserPublic(BaseModel):
    """A user as an API response. Deliberately has no `password_hash`."""

    model_config = ConfigDict(extra="forbid")

    id: str
    email: EmailStr
    full_name: str
    role: UserRole
    branch: Branch | None = None
    is_active: bool
    created_at: datetime

    @property
    def is_admin(self) -> bool:
        return self.role is UserRole.ADMIN


class UserRecord(UserPublic):
    """Internal view: adds the secrets needed to authenticate."""

    password_hash: str
    token_version: int
    last_login_at: datetime | None = None

    def to_public(self) -> UserPublic:
        return UserPublic(**self.model_dump(include=set(UserPublic.model_fields)))


def normalise_email(email: str) -> str:
    return email.strip().lower()


def parse_user_id(value: str) -> ObjectId | None:
    try:
        return ObjectId(value)
    except (InvalidId, TypeError):
        return None


class UserRepository:
    def __init__(self, database: AsyncDatabase) -> None:
        self._collection = database[USERS]

    @staticmethod
    def _to_public(document: dict) -> UserPublic:
        return UserPublic(
            id=str(document["_id"]),
            email=document["email"],
            full_name=document["full_name"],
            role=document["role"],
            branch=document.get("branch"),
            is_active=document.get("is_active", True),
            created_at=document["created_at"],
        )

    @staticmethod
    def _to_record(document: dict) -> UserRecord:
        return UserRecord(
            **UserRepository._to_public(document).model_dump(),
            password_hash=document["password_hash"],
            token_version=document.get("token_version", 0),
            last_login_at=document.get("last_login_at"),
        )

    def _live(self) -> dict:
        return {"deleted_at": None}

    async def find_by_email(self, email: str) -> UserRecord | None:
        document = await self._collection.find_one(
            {**self._live(), "email": normalise_email(email)}
        )
        return None if document is None else self._to_record(document)

    async def find_by_id(self, user_id: str) -> UserRecord | None:
        """Internal record: callers need `token_version` to validate a live session."""
        object_id = parse_user_id(user_id)
        if object_id is None:
            return None
        document = await self._collection.find_one({**self._live(), "_id": object_id})
        return None if document is None else self._to_record(document)

    async def create(
        self,
        *,
        email: str,
        password_hash: str,
        full_name: str,
        role: UserRole,
        branch: Branch | None = None,
    ) -> UserPublic:
        now = datetime.now(UTC)
        document = {
            "email": normalise_email(email),
            "password_hash": password_hash,
            "full_name": full_name,
            "role": role.value,
            "branch": None if branch is None else branch.value,
            "is_active": True,
            "token_version": 0,
            "last_login_at": None,
            "created_at": now,
            "updated_at": now,
            "deleted_at": None,
        }
        result = await self._collection.insert_one(document)
        return self._to_public({**document, "_id": result.inserted_id})

    async def touch_last_login(self, user_id: str) -> None:
        object_id = parse_user_id(user_id)
        if object_id is None:
            return
        now = datetime.now(UTC)
        await self._collection.update_one(
            {"_id": object_id},
            {"$set": {"last_login_at": now, "updated_at": now}},
        )

    async def update_password_hash(self, user_id: str, password_hash: str) -> None:
        object_id = parse_user_id(user_id)
        if object_id is None:
            return
        await self._collection.update_one(
            {"_id": object_id},
            {"$set": {"password_hash": password_hash, "updated_at": datetime.now(UTC)}},
        )

    async def bump_token_version(self, user_id: str) -> int:
        """Invalidate every token already issued to this user (logout, §4.3)."""
        object_id = parse_user_id(user_id)
        if object_id is None:
            return 0
        document = await self._collection.find_one_and_update(
            {"_id": object_id},
            {"$inc": {"token_version": 1}, "$set": {"updated_at": datetime.now(UTC)}},
            projection={"token_version": True},
            return_document=ReturnDocument.AFTER,
        )
        return 0 if document is None else int(document.get("token_version", 0))
