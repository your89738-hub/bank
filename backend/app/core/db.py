"""MongoDB Atlas client wiring.

Two credential layouts are supported, because both are legitimate:

1. **Embedded** — the whole string comes from Atlas with the password inside
   (`mongodb+srv://user:pass@host/...`). Nothing else is needed.
2. **Split** — the URI carries only the host and options, and the username and
   password come from their own variables. This avoids percent-encoding mistakes
   when the password contains characters such as `@`, `$`, `:` or `/`.

FastAPI uses the async client; Celery workers use the synchronous one. Both are the
same PyMongo package — Motor is not used (deprecated, end-of-life 2026-05-14).
"""

from functools import lru_cache

from pymongo import AsyncMongoClient, MongoClient
from pymongo.asynchronous.database import AsyncDatabase

from app.core.config import settings


def has_embedded_credentials() -> bool:
    """True when the configured URI already contains `user:pass@`."""
    _, _, remainder = settings.mongodb_uri.partition("://")
    authority = remainder.split("/", 1)[0]
    return "@" in authority


def _client_kwargs() -> dict[str, object]:
    common: dict[str, object] = {
        "serverSelectionTimeoutMS": settings.mongodb_timeout_ms,
        "appname": f"{settings.app_name} ({settings.environment})",
    }
    if has_embedded_credentials():
        # Credentials are inside the URI; adding them again would conflict.
        return common
    settings.require_credentials()
    return {
        **common,
        "username": settings.mongodb_user,
        "password": settings.mongodb_password,
        "authSource": settings.mongodb_auth_source,
    }


@lru_cache
def get_async_client() -> AsyncMongoClient:
    """Client for FastAPI request handlers and background tasks."""
    settings.require_mongodb()
    return AsyncMongoClient(settings.mongodb_uri, **_client_kwargs())


@lru_cache
def get_sync_client() -> MongoClient:
    """Client for Celery workers and command-line scripts."""
    settings.require_mongodb()
    return MongoClient(settings.mongodb_uri, **_client_kwargs())


def get_database() -> AsyncDatabase:
    """The application database (async handle)."""
    return get_async_client()[settings.mongodb_db]


async def ping() -> bool:
    """Return True when Atlas answers. Used by readiness checks and tests."""
    await get_async_client().admin.command("ping")
    return True


async def close_async_client() -> None:
    """Release the async client on application shutdown, if one was created."""
    if get_async_client.cache_info().currsize:
        await get_async_client().close()
