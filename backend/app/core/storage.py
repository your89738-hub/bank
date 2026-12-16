"""Form image storage (§7, D38).

The specification puts uploaded forms in MinIO / S3-compatible storage. This module is the
only place that touches a filesystem or an object store, so the rest of the backend works
against `StorageBackend` and no route knows where the bytes actually land.

- `LocalStorage` writes under `OPENFLOW_STORAGE_LOCAL_DIR` (default `var/forms`). It is the
  default so development and tests need no MinIO instance.
- `S3Storage` uploads to any S3-compatible endpoint (MinIO, AWS S3). `boto3` is an optional
  extra (`pip install -e ".[storage]"`) and is imported lazily, so the default install has
  no extra dependency and no client object is built per request.

Uploads arrive as an async iterator of request bytes: the API never buffers a whole image
and the bytes never travel through MongoDB. `stage` writes to a temp file while hashing and
counting; `commit` moves that file into its final key. A caller that rejects the upload
just discards the staged file.
"""

from __future__ import annotations

import hashlib
import os
import tempfile
from abc import ABC, abstractmethod
from collections.abc import AsyncIterator
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

import anyio

from app.core.config import settings

MAX_UPLOAD_BYTES = 25 * 1024 * 1024
SNIFF_BYTES = 32
CHUNK_SIZE = 64 * 1024

# (signature, content type, file suffix). Only images are accepted: the Phase 6 pipeline
# reads pixels, and D18 already rules out anything that is not a scanned page.
IMAGE_SIGNATURES: tuple[tuple[bytes, str, str], ...] = (
    (b"\x89PNG\r\n\x1a\n", "image/png", ".png"),
    (b"\xff\xd8\xff", "image/jpeg", ".jpg"),
    (b"II*\x00", "image/tiff", ".tif"),
    (b"MM\x00*", "image/tiff", ".tif"),
)


class StorageError(Exception):
    """Base class for upload failures the API turns into a 4xx response."""


class UploadTooLarge(StorageError):
    def __init__(self, limit: int) -> None:
        super().__init__(f"Upload exceeds the {limit} byte limit")
        self.limit = limit


class EmptyUpload(StorageError):
    def __init__(self) -> None:
        super().__init__("The uploaded file is empty")


def sniff_image(head: bytes) -> tuple[str, str] | None:
    """Return `(content_type, suffix)` from the first bytes, or None if it is not an image.

    The declared filename and browser content type are not trusted; the bytes decide.
    """
    for signature, content_type, suffix in IMAGE_SIGNATURES:
        if head.startswith(signature):
            return content_type, suffix
    if head[:4] == b"RIFF" and head[8:12] == b"WEBP":
        return "image/webp", ".webp"
    return None


@dataclass(frozen=True)
class StagedFile:
    """A request body written to a temp file, hashed but not yet stored under its key."""

    path: Path
    sha256: str
    size: int
    head: bytes


@dataclass(frozen=True)
class StoredBlob:
    key: str
    sha256: str
    size_bytes: int


async def _stage_to_temp(
    chunks: AsyncIterator[bytes], *, max_bytes: int, directory: Path
) -> StagedFile:
    """Stream a request body to a temp file, enforcing the size cap as it grows."""
    await anyio.to_thread.run_sync(lambda: directory.mkdir(parents=True, exist_ok=True))
    handle = await anyio.to_thread.run_sync(
        lambda: tempfile.NamedTemporaryFile(  # noqa: SIM115 - closed manually below
            delete=False, dir=directory, prefix="staged-"
        )
    )
    path = Path(handle.name)
    digest = hashlib.sha256()
    size = 0
    head = b""
    try:
        async for chunk in chunks:
            if not chunk:
                continue
            size += len(chunk)
            if size > max_bytes:
                raise UploadTooLarge(max_bytes)
            if len(head) < SNIFF_BYTES:
                head += chunk[: SNIFF_BYTES - len(head)]
            digest.update(chunk)
            await anyio.to_thread.run_sync(handle.write, chunk)
        await anyio.to_thread.run_sync(handle.flush)
        await anyio.to_thread.run_sync(handle.close)
    except BaseException:
        if not handle.closed:
            await anyio.to_thread.run_sync(handle.close)
        await _remove(path)
        raise

    if size == 0:
        await _remove(path)
        raise EmptyUpload()
    return StagedFile(path=path, sha256=digest.hexdigest(), size=size, head=head)


async def _remove(path: Path) -> None:
    await anyio.to_thread.run_sync(lambda: path.unlink(missing_ok=True))


def _safe_relative(key: str) -> Path:
    """Reject absolute keys and traversal: a key is always a relative path."""
    candidate = Path(key)
    if candidate.is_absolute() or any(part in ("..", "") for part in candidate.parts):
        raise ValueError("Storage key must be a relative path without traversal")
    return candidate


class StorageBackend(ABC):
    """What the API needs from a store. Keys are relative, e.g. `forms/<owner>/<sha>.jpg`."""

    bucket: str

    @abstractmethod
    async def stage(self, chunks: AsyncIterator[bytes], *, max_bytes: int) -> StagedFile:
        """Write the request body to a temp file. Raises `UploadTooLarge`/`EmptyUpload`."""

    @abstractmethod
    async def commit(self, staged: StagedFile, key: str) -> StoredBlob:
        """Move a staged file to its final key, replacing an identical blob if present."""

    @abstractmethod
    async def discard(self, staged: StagedFile) -> None:
        """Drop a staged file the caller decided not to keep. Safe to call twice."""

    @abstractmethod
    def stream(self, key: str) -> AsyncIterator[bytes]:
        """Yield a stored blob in chunks, for `StreamingResponse`."""

    @abstractmethod
    async def delete(self, key: str) -> None:
        """Remove a blob. Soft-deleted rows keep their blob, so this is rare (D38)."""

    @abstractmethod
    async def exists(self, key: str) -> bool:
        """Whether a blob exists; used by health checks and tests."""


class LocalStorage(StorageBackend):
    """Disk storage under a single root directory (default `var/forms`)."""

    def __init__(self, root: str | Path, *, bucket: str = "local") -> None:
        self._root = Path(root).expanduser().resolve()
        self.bucket = bucket

    @property
    def root(self) -> Path:
        return self._root

    def _path(self, key: str) -> Path:
        return self._root / _safe_relative(key)

    async def stage(self, chunks: AsyncIterator[bytes], *, max_bytes: int) -> StagedFile:
        return await _stage_to_temp(
            chunks, max_bytes=max_bytes, directory=self._root / ".incoming"
        )

    async def commit(self, staged: StagedFile, key: str) -> StoredBlob:
        target = self._path(key)
        await anyio.to_thread.run_sync(lambda: target.parent.mkdir(parents=True, exist_ok=True))
        # Same bytes under the same content-addressed key: replacing is a no-op for readers.
        await anyio.to_thread.run_sync(
            lambda: os.replace(staged.path, target)
        )
        return StoredBlob(key=key, sha256=staged.sha256, size_bytes=staged.size)

    async def discard(self, staged: StagedFile) -> None:
        await _remove(staged.path)

    async def stream(self, key: str) -> AsyncIterator[bytes]:
        path = self._path(key)
        handle = await anyio.open_file(path, "rb")
        try:
            while True:
                chunk = await handle.read(CHUNK_SIZE)
                if not chunk:
                    break
                yield chunk
        finally:
            await handle.aclose()

    async def delete(self, key: str) -> None:
        await _remove(self._path(key))

    async def exists(self, key: str) -> bool:
        return await anyio.to_thread.run_sync(self._path(key).is_file)


class S3Storage(StorageBackend):
    """Any S3-compatible object store (MinIO in deployment, §7)."""

    def __init__(
        self,
        *,
        bucket: str,
        endpoint: str = "",
        region: str = "us-east-1",
        access_key: str,
        secret_key: str,
        temp_dir: str | Path | None = None,
    ) -> None:
        try:
            import boto3
        except ImportError as error:  # pragma: no cover - exercised only without the extra
            raise RuntimeError(
                "S3 storage needs boto3: pip install -e \".[storage]\" in backend/"
            ) from error

        self.bucket = bucket
        self._temp_dir = Path(temp_dir or tempfile.gettempdir())
        self._client = boto3.client(
            "s3",
            endpoint_url=endpoint or None,
            region_name=region,
            aws_access_key_id=access_key,
            aws_secret_access_key=secret_key,
        )

    async def stage(self, chunks: AsyncIterator[bytes], *, max_bytes: int) -> StagedFile:
        return await _stage_to_temp(
            chunks, max_bytes=max_bytes, directory=self._temp_dir / "openflow-uploads"
        )

    async def commit(self, staged: StagedFile, key: str) -> StoredBlob:
        await anyio.to_thread.run_sync(
            lambda: self._client.upload_file(str(staged.path), self.bucket, key)
        )
        await self.discard(staged)
        return StoredBlob(key=key, sha256=staged.sha256, size_bytes=staged.size)

    async def discard(self, staged: StagedFile) -> None:
        await _remove(staged.path)

    async def stream(self, key: str) -> AsyncIterator[bytes]:
        body = await anyio.to_thread.run_sync(
            lambda: self._client.get_object(Bucket=self.bucket, Key=key)["Body"]
        )
        try:
            while True:
                chunk: bytes = await anyio.to_thread.run_sync(body.read, CHUNK_SIZE)
                if not chunk:
                    break
                yield chunk
        finally:
            await anyio.to_thread.run_sync(body.close)

    async def delete(self, key: str) -> None:
        await anyio.to_thread.run_sync(
            lambda: self._client.delete_object(Bucket=self.bucket, Key=key)
        )

    async def exists(self, key: str) -> bool:
        def head() -> bool:
            from botocore.exceptions import ClientError

            try:
                self._client.head_object(Bucket=self.bucket, Key=key)
            except ClientError:
                return False
            return True

        return await anyio.to_thread.run_sync(head)


def storage_key(owner_id: str, sha256: str, suffix: str) -> str:
    """Content-addressed key: identical bytes land on one object, which is also dedupe."""
    return f"forms/{owner_id}/{sha256}{suffix}"


@lru_cache
def get_storage() -> StorageBackend:
    """One backend per process; tests override the FastAPI dependency instead."""
    if settings.use_s3_storage:
        settings.require_s3()
        return S3Storage(
            bucket=settings.storage_bucket,
            endpoint=settings.storage_s3_endpoint,
            region=settings.storage_s3_region,
            access_key=settings.storage_s3_access_key,
            secret_key=settings.storage_s3_secret_key,
        )
    return LocalStorage(settings.storage_local_dir, bucket="local")
