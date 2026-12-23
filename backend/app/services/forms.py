"""Uploaded form images (§5 step 1, §6 `bank_forms`, D38).

A row here says "this user uploaded this image at this moment". The bytes live in the
storage backend; `object_key`, `sha256`, `content_type` and `size_bytes` are the reference
the reader needs. Deduplication is per owner: uploading the same scan twice returns the
first row instead of a second copy. Soft delete keeps both the row and the blob, because
an audit trail must survive (§4.3).
"""

from __future__ import annotations

import re
import secrets
from datetime import UTC, datetime
from typing import Any

from pydantic import BaseModel, ConfigDict
from pymongo.asynchronous.database import AsyncDatabase
from pymongo.errors import DuplicateKeyError

from app.models.enums import Branch, PipelineStage, RecordStatus, StageState
from app.services.users import UserPublic

BANK_FORMS = "bank_forms"
PROCESSING_STATUS = "processing_status"
# The M CB form has four pages; page 01 is primary and the rest are references (D55).
MAX_FORM_PAGES = 4

# Crockford-style alphabet: no I, L, O or U, so a form ID cannot be misread over a phone.
_ID_ALPHABET = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"


def new_form_id(now: datetime | None = None, *, length: int = 6) -> str:
    """`FRM-<year>-<6 chars>`, e.g. FRM-2026-7K4Q2M."""
    year = (now or datetime.now(UTC)).year
    body = "".join(secrets.choice(_ID_ALPHABET) for _ in range(length))
    return f"FRM-{year}-{body}"


class FormPageRow(BaseModel):
    """Public metadata for one page; storage keys never reach the browser."""

    model_config = ConfigDict(extra="forbid")

    index: int
    original_filename: str
    content_type: str
    size_bytes: int
    created_at: datetime


class FormRow(BaseModel):
    """One uploaded form as a table row. `duplicate` is only true on the upload reply.

    `pages` always includes the primary page at index 0, then attached reference pages.
    """

    model_config = ConfigDict(extra="forbid")

    id: str
    form_id: str
    branch: Branch
    original_filename: str
    content_type: str
    size_bytes: int
    status: RecordStatus
    owner_id: str
    owner_name: str | None = None
    created_at: datetime
    duplicate: bool = False
    training_consent: bool = False
    pages: list[FormPageRow] = []
    page_count: int = 1


class FormFile(BaseModel):
    """Where the blob is and how to label it when it is streamed back."""

    model_config = ConfigDict(extra="forbid")

    key: str
    content_type: str
    filename: str
    size_bytes: int


class FormRepository:
    def __init__(self, database: AsyncDatabase) -> None:
        self._collection = database[BANK_FORMS]
        self._status = database[PROCESSING_STATUS]

    @staticmethod
    def _to_row(document: dict) -> FormRow:
        pages = [
            FormPageRow(
                index=0,
                original_filename=document["original_filename"],
                content_type=document["content_type"],
                size_bytes=int(document["size_bytes"]),
                created_at=document["created_at"],
            )
        ]
        for offset, page in enumerate(document.get("pages") or [], start=1):
            pages.append(
                FormPageRow(
                    index=offset,
                    original_filename=page["original_filename"],
                    content_type=page["content_type"],
                    size_bytes=int(page["size_bytes"]),
                    created_at=page["created_at"],
                )
            )
        return FormRow(
            id=str(document["_id"]),
            form_id=document["form_id"],
            branch=document["branch"],
            original_filename=document["original_filename"],
            content_type=document["content_type"],
            size_bytes=int(document["size_bytes"]),
            status=document.get("status", RecordStatus.DRAFT),
            owner_id=document["owner_id"],
            created_at=document["created_at"],
            training_consent=bool(document.get("training_consent", False)),
            pages=pages,
            page_count=len(pages),
        )

    def _scope(self, viewer: UserPublic) -> dict:
        """Admins list every upload; a General User only their own (D11)."""
        query: dict = {"deleted_at": None}
        if not viewer.is_admin:
            query["owner_id"] = viewer.id
        return query

    async def find_duplicate(self, owner_id: str, sha256: str) -> FormRow | None:
        document = await self._collection.find_one(
            {"owner_id": owner_id, "sha256": sha256, "deleted_at": None}
        )
        return None if document is None else self._to_row(document)

    async def create(
        self,
        *,
        viewer: UserPublic,
        branch: Branch,
        form_id: str,
        original_filename: str,
        content_type: str,
        size_bytes: int,
        sha256: str,
        bucket: str,
        object_key: str,
        training_consent: bool = False,
    ) -> tuple[FormRow, bool]:
        """Insert the row. Returns `(row, duplicate)`; a lost race returns the winner."""
        now = datetime.now(UTC)
        document: dict[str, Any] = {
            "form_id": form_id,
            "owner_id": viewer.id,
            "branch": branch.value,
            "original_filename": original_filename,
            "content_type": content_type,
            "size_bytes": size_bytes,
            "sha256": sha256,
            "bucket": bucket,
            "object_key": object_key,
            "status": RecordStatus.DRAFT.value,
            "training_consent": bool(training_consent),
            "created_at": now,
            "updated_at": now,
            "deleted_at": None,
        }
        try:
            result = await self._collection.insert_one(document)
        except DuplicateKeyError:
            # `uq_owner_sha256` fired: a parallel upload of the same bytes won the race.
            existing = await self.find_duplicate(viewer.id, sha256)
            if existing is None:
                raise
            return existing.model_copy(update={"duplicate": True}), True
        return self._to_row({**document, "_id": result.inserted_id}), False

    async def mark_received(self, form_id: str, *, message: str | None = None) -> None:
        """Record §5 step 2 for this form: the backend received the image."""
        now = datetime.now(UTC)
        await self._status.update_one(
            {"form_id": form_id, "stage": PipelineStage.UPLOAD.value},
            {
                "$set": {
                    "state": StageState.DONE.value,
                    "message": message,
                    "finished_at": now,
                    "updated_at": now,
                    "deleted_at": None,
                },
                "$setOnInsert": {"started_at": now, "created_at": now},
            },
            upsert=True,
        )

    async def start_stage(
        self, form_id: str, stage: PipelineStage, *, message: str | None = None
    ) -> None:
        """Mark one §5 processing stage as running for this form."""
        now = datetime.now(UTC)
        await self._status.update_one(
            {"form_id": form_id, "stage": stage.value},
            {
                "$set": {
                    "state": StageState.RUNNING.value,
                    "message": message,
                    "started_at": now,
                    "finished_at": None,
                    "updated_at": now,
                    "deleted_at": None,
                },
                "$setOnInsert": {"created_at": now},
            },
            upsert=True,
        )

    async def finish_stage(
        self,
        form_id: str,
        stage: PipelineStage,
        *,
        state: StageState = StageState.DONE,
        message: str | None = None,
    ) -> None:
        """Finish a stage as done or failed; the timestamp is kept for throughput reports."""
        now = datetime.now(UTC)
        await self._status.update_one(
            {"form_id": form_id, "stage": stage.value},
            {
                "$set": {
                    "state": state.value,
                    "message": message,
                    "finished_at": now,
                    "updated_at": now,
                    "deleted_at": None,
                },
                "$setOnInsert": {"started_at": now, "created_at": now},
            },
            upsert=True,
        )

    async def set_status(
        self,
        form_id: str,
        status: RecordStatus,
        *,
        expected: RecordStatus | None = None,
    ) -> bool:
        """Move a live form to a new lifecycle status.

        Passing `expected` makes the update conditional, so two concurrent verification
        requests cannot both settle the same form (the loser gets `False`).
        """
        query: dict[str, Any] = {"form_id": form_id, "deleted_at": None}
        if expected is not None:
            query["status"] = expected.value
        result = await self._collection.update_one(
            query,
            {"$set": {"status": status.value, "updated_at": datetime.now(UTC)}},
        )
        return result.matched_count == 1

    async def list_rows(
        self,
        viewer: UserPublic,
        *,
        search: str | None = None,
        branch: Branch | None = None,
        status: RecordStatus | None = None,
        page: int = 1,
        limit: int = 20,
    ) -> tuple[list[FormRow], int]:
        query = self._scope(viewer)
        if branch is not None:
            query["branch"] = branch.value
        if status is not None:
            query["status"] = status.value
        if search:
            escaped = re.escape(search.strip())
            query["$or"] = [
                {"form_id": {"$regex": escaped, "$options": "i"}},
                {"original_filename": {"$regex": escaped, "$options": "i"}},
            ]

        total = await self._collection.count_documents(query)
        cursor = (
            self._collection.find(query)
            .sort("created_at", -1)
            .skip(max(0, (page - 1) * limit))
            .limit(limit)
        )
        documents = await cursor.to_list(length=limit)
        return [self._to_row(document) for document in documents], total

    async def _find(self, viewer: UserPublic, form_id: str) -> dict | None:
        return await self._collection.find_one({**self._scope(viewer), "form_id": form_id})

    async def get_row(self, viewer: UserPublic, form_id: str) -> FormRow | None:
        document = await self._find(viewer, form_id)
        return None if document is None else self._to_row(document)

    async def get_file(self, viewer: UserPublic, form_id: str) -> FormFile | None:
        document = await self._find(viewer, form_id)
        if document is None:
            return None
        return FormFile(
            key=document["object_key"],
            content_type=document["content_type"],
            filename=document["original_filename"],
            size_bytes=int(document["size_bytes"]),
        )

    async def append_page(
        self,
        *,
        viewer: UserPublic,
        form_id: str,
        original_filename: str,
        content_type: str,
        size_bytes: int,
        sha256: str,
        object_key: str,
        now: datetime | None = None,
    ) -> FormRow | None:
        """Atomically attach one reference page to a live draft form (D55).

        Returns the updated row, or `None` when the form is closed, full or already
        contains the same page bytes.
        """
        moment = now or datetime.now(UTC)
        result = await self._collection.update_one(
            {
                **self._scope(viewer),
                "form_id": form_id,
                "status": RecordStatus.DRAFT.value,
                "sha256": {"$ne": sha256},
                "pages.sha256": {"$ne": sha256},
                "$expr": {
                    "$lt": [
                        {"$size": {"$ifNull": ["$pages", []]}},
                        MAX_FORM_PAGES - 1,
                    ]
                },
            },
            {
                "$push": {
                    "pages": {
                        "original_filename": original_filename,
                        "content_type": content_type,
                        "size_bytes": size_bytes,
                        "sha256": sha256,
                        "object_key": object_key,
                        "created_at": moment,
                    }
                },
                "$set": {"updated_at": moment},
            },
        )
        if result.matched_count != 1:
            return None
        document = await self._find(viewer, form_id)
        return None if document is None else self._to_row(document)

    async def page_has_sha(self, form_id: str, sha256: str) -> bool:
        document = await self._collection.find_one(
            {"form_id": form_id, "deleted_at": None},
            {"sha256": True, "pages.sha256": True},
        )
        if document is None:
            return False
        if document.get("sha256") == sha256:
            return True
        return any(page.get("sha256") == sha256 for page in document.get("pages") or [])

    async def get_page_file(
        self, viewer: UserPublic, form_id: str, page_index: int
    ) -> FormFile | None:
        """Stream metadata for the primary page (0) or an attached page (1..n)."""
        if page_index < 0:
            return None
        document = await self._find(viewer, form_id)
        if document is None:
            return None
        if page_index == 0:
            return FormFile(
                key=document["object_key"],
                content_type=document["content_type"],
                filename=document["original_filename"],
                size_bytes=int(document["size_bytes"]),
            )
        pages = document.get("pages") or []
        if page_index > len(pages):
            return None
        page = pages[page_index - 1]
        return FormFile(
            key=page["object_key"],
            content_type=page["content_type"],
            filename=page["original_filename"],
            size_bytes=int(page["size_bytes"]),
        )

    async def withdraw_training_consent(self, viewer: UserPublic, form_id: str) -> bool:
        """Set the owner's consent flag off without touching the upload itself (D50)."""
        now = datetime.now(UTC)
        result = await self._collection.update_one(
            {**self._scope(viewer), "form_id": form_id},
            {"$set": {"training_consent": False, "updated_at": now}},
        )
        return result.matched_count == 1

    async def soft_delete(self, viewer: UserPublic, form_id: str) -> bool:
        """§4.3: `deleted_at` is set, the row and its blob stay for the audit trail."""
        now = datetime.now(UTC)
        result = await self._collection.update_one(
            {**self._scope(viewer), "form_id": form_id},
            {"$set": {"deleted_at": now, "updated_at": now}},
        )
        return result.matched_count == 1
