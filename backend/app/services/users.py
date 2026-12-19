"""User accounts: the only place that reads `users` (D22, §4).

The repository keeps the password hash inside the process and hands out `UserPublic`
for anything that leaves the backend. Callers never see `password_hash` by accident.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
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

    async def names_for(self, user_ids: Iterable[str]) -> dict[str, str]:
        """Map ids to display names for tables that show who did something."""
        object_ids = [parse_user_id(value) for value in user_ids]
        wanted = [value for value in object_ids if value is not None]
        if not wanted:
            return {}
        cursor = self._collection.find(
            {"_id": {"$in": wanted}}, projection={"full_name": True}
        )
        return {
            str(document["_id"]): document["full_name"] async for document in cursor
        }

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

    # --- administration (Phase 4, §4.2) -------------------------------------------

    async def list_accounts(
        self,
        *,
        search: str | None = None,
        role: UserRole | None = None,
        branch: Branch | None = None,
        is_active: bool | None = None,
        page: int = 1,
        limit: int = 20,
    ) -> tuple[list[UserPublic], int]:
        query: dict = self._live()
        if role is not None:
            query["role"] = role.value
        if branch is not None:
            query["branch"] = branch.value
        if is_active is not None:
            query["is_active"] = is_active
        if search:
            escaped = re.escape(search.strip())
            query["$or"] = [
                {"email": {"$regex": escaped, "$options": "i"}},
                {"full_name": {"$regex": escaped, "$options": "i"}},
            ]

        total = await self._collection.count_documents(query)
        cursor = (
            self._collection.find(query)
            .sort("created_at", -1)
            .skip(max(0, (page - 1) * limit))
            .limit(limit)
        )
        documents = await cursor.to_list(length=limit)
        return [self._to_public(document) for document in documents], total

    async def update_account(self, user_id: str, changes: dict) -> UserPublic | None:
        """Apply a partial update. A role change also invalidates existing tokens."""
        object_id = parse_user_id(user_id)
        if object_id is None:
            return None

        update: dict = {"updated_at": datetime.now(UTC)}
        if "full_name" in changes:
            update["full_name"] = changes["full_name"]
        if "branch" in changes:
            update["branch"] = changes["branch"]
        if "role" in changes:
            update["role"] = changes["role"]
        if "is_active" in changes:
            update["is_active"] = changes["is_active"]

        document = await self._collection.find_one_and_update(
            {**self._live(), "_id": object_id},
            {"$set": update, "$inc": {"token_version": 1}},
            return_document=ReturnDocument.AFTER,
        )
        return None if document is None else self._to_public(document)

    async def set_password(self, user_id: str, password_hash: str) -> bool:
        """Administrator reset. Also revokes the account's existing sessions."""
        object_id = parse_user_id(user_id)
        if object_id is None:
            return False
        result = await self._collection.update_one(
            {**self._live(), "_id": object_id},
            {
                "$set": {"password_hash": password_hash, "updated_at": datetime.now(UTC)},
                "$inc": {"token_version": 1},
            },
        )
        return result.matched_count == 1

    async def soft_delete(self, user_id: str) -> bool:
        """§4.3: the account is closed, the document stays."""
        object_id = parse_user_id(user_id)
        if object_id is None:
            return False
        now = datetime.now(UTC)
        result = await self._collection.update_one(
            {**self._live(), "_id": object_id},
            {
                "$set": {"deleted_at": now, "is_active": False, "updated_at": now},
                "$inc": {"token_version": 1},
            },
        )
        return result.matched_count == 1

    async def restore_account(
        self,
        user_id: str,
        *,
        full_name: str,
        role: UserRole,
        branch: Branch | None,
        is_active: bool,
    ) -> UserPublic | None:
        """Undo a concurrent update/delete that would have left zero active admins (D45).

        `deleted_at` is cleared so a reverted soft delete brings the account back. The
        token version is bumped again so any session issued around the race is revoked.
        """
        object_id = parse_user_id(user_id)
        if object_id is None:
            return None
        now = datetime.now(UTC)
        document = await self._collection.find_one_and_update(
            {"_id": object_id},
            {
                "$set": {
                    "full_name": full_name,
                    "role": role.value,
                    "branch": None if branch is None else branch.value,
                    "is_active": is_active,
                    "deleted_at": None,
                    "updated_at": now,
                },
                "$inc": {"token_version": 1},
            },
            return_document=ReturnDocument.AFTER,
        )
        return None if document is None else self._to_public(document)

    async def count_by_role(self) -> dict[str, int]:
        counts = {"admin": 0, "user": 0}
        cursor = await self._collection.aggregate(
            [{"$match": self._live()}, {"$group": {"_id": "$role", "n": {"$sum": 1}}}]
        )
        async for row in cursor:
            if row["_id"] in counts:
                counts[row["_id"]] = int(row["n"])
        return counts

    async def count_accounts(
        self, *, role: UserRole | None = None, is_active: bool | None = None
    ) -> int:
        query: dict = self._live()
        if role is not None:
            query["role"] = role.value
        if is_active is not None:
            query["is_active"] = is_active
        return await self._collection.count_documents(query)

    async def change_password(self, user_id: str, password_hash: str) -> int:
        """The user's own password change. Returns the new token version."""
        object_id = parse_user_id(user_id)
        if object_id is None:
            return 0
        document = await self._collection.find_one_and_update(
            {**self._live(), "_id": object_id},
            {
                "$set": {"password_hash": password_hash, "updated_at": datetime.now(UTC)},
                "$inc": {"token_version": 1},
            },
            projection={"token_version": True},
            return_document=ReturnDocument.AFTER,
        )
        return 0 if document is None else int(document.get("token_version", 0))
