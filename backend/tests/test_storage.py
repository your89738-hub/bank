"""Staging, hashing, content sniffing and the local backend (D38)."""

from __future__ import annotations

import asyncio
import hashlib
from collections.abc import AsyncIterator
from pathlib import Path

import pytest

from app.core.storage import (
    EmptyUpload,
    LocalStorage,
    StagedFile,
    UploadTooLarge,
    sniff_image,
    storage_key,
)

PNG = b"\x89PNG\r\n\x1a\n" + bytes(range(256)) * 4
JPEG = b"\xff\xd8\xff\xe0" + b"jpeg-body"
TIFF_LE = b"II*\x00" + b"tiff-body"
TIFF_BE = b"MM\x00*" + b"tiff-body"
WEBP = b"RIFF" + (12).to_bytes(4, "little") + b"WEBPVP8 " + b"webp-body"


async def _chunks(data: bytes, size: int = 7) -> AsyncIterator[bytes]:
    for start in range(0, len(data), size):
        yield data[start : start + size]


async def _stage(storage: LocalStorage, data: bytes, max_bytes: int = 4096) -> StagedFile:
    return await storage.stage(_chunks(data), max_bytes=max_bytes)


async def _collect(stream: AsyncIterator[bytes]) -> bytes:
    return b"".join([chunk async for chunk in stream])


def test_stage_hashes_counts_and_sniffs(tmp_path: Path) -> None:
    storage = LocalStorage(tmp_path)

    staged = asyncio.run(_stage(storage, PNG))

    assert staged.sha256 == hashlib.sha256(PNG).hexdigest()
    assert staged.size == len(PNG)
    assert staged.head.startswith(b"\x89PNG")
    assert staged.path.is_file()


def test_commit_then_stream_round_trips(tmp_path: Path) -> None:
    storage = LocalStorage(tmp_path)
    key = storage_key("507f1f77bcf86cd799439011", "b" * 64, ".png")

    async def scenario() -> bytes:
        staged = await _stage(storage, PNG)
        blob = await storage.commit(staged, key)
        assert blob.key == key
        assert await storage.exists(key)
        return await _collect(storage.stream(key))

    assert asyncio.run(scenario()) == PNG
    assert (tmp_path / key).read_bytes() == PNG


def test_commit_removes_the_staged_file(tmp_path: Path) -> None:
    storage = LocalStorage(tmp_path)

    async def scenario() -> None:
        staged = await _stage(storage, PNG)
        await storage.commit(staged, "forms/x.png")
        assert not staged.path.exists()

    asyncio.run(scenario())


def test_empty_upload_is_rejected(tmp_path: Path) -> None:
    storage = LocalStorage(tmp_path)

    with pytest.raises(EmptyUpload):
        asyncio.run(_stage(storage, b""))

    assert list((tmp_path / ".incoming").iterdir()) == []


def test_oversize_upload_is_rejected_and_cleaned_up(tmp_path: Path) -> None:
    storage = LocalStorage(tmp_path)

    with pytest.raises(UploadTooLarge):
        asyncio.run(_stage(storage, PNG, max_bytes=100))

    assert list((tmp_path / ".incoming").iterdir()) == []


def test_discard_removes_the_staged_file(tmp_path: Path) -> None:
    storage = LocalStorage(tmp_path)
    staged = asyncio.run(_stage(storage, PNG))

    asyncio.run(storage.discard(staged))

    assert not staged.path.exists()


def test_delete_removes_a_stored_blob(tmp_path: Path) -> None:
    storage = LocalStorage(tmp_path)

    async def scenario() -> None:
        staged = await _stage(storage, PNG)
        await storage.commit(staged, "forms/x.png")
        await storage.delete("forms/x.png")
        assert await storage.exists("forms/x.png") is False

    asyncio.run(scenario())


def test_keys_cannot_escape_the_root(tmp_path: Path) -> None:
    storage = LocalStorage(tmp_path)

    with pytest.raises(ValueError):
        asyncio.run(storage.exists("../outside.png"))
    with pytest.raises(ValueError):
        asyncio.run(storage.delete("C:/Windows/system.ini"))


@pytest.mark.parametrize(
    ("head", "expected"),
    [
        (PNG, ("image/png", ".png")),
        (JPEG, ("image/jpeg", ".jpg")),
        (TIFF_LE, ("image/tiff", ".tif")),
        (TIFF_BE, ("image/tiff", ".tif")),
        (WEBP, ("image/webp", ".webp")),
    ],
)
def test_sniff_image_accepts_the_supported_formats(
    head: bytes, expected: tuple[str, str]
) -> None:
    assert sniff_image(head) == expected


@pytest.mark.parametrize("head", [b"", b"GIF89a....", b"%PDF-1.7", b"RIFF0000WAVE"])
def test_sniff_image_rejects_anything_else(head: bytes) -> None:
    assert sniff_image(head) is None


def test_storage_key_is_content_addressed() -> None:
    key = storage_key("507f1f77bcf86cd799439011", "c" * 64, ".jpg")

    assert key == f"forms/507f1f77bcf86cd799439011/{'c' * 64}.jpg"
