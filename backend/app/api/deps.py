"""Shared FastAPI dependencies.

Tests override these functions with `app.dependency_overrides`, so no route ever needs a
real database to be exercised.
"""

from __future__ import annotations

from typing import Annotated

from fastapi import Depends
from pymongo.asynchronous.database import AsyncDatabase

from app.core.db import get_database as _get_database
from app.services.audit import AuditRepository
from app.services.customers import CustomerRepository
from app.services.users import UserRepository


def get_database() -> AsyncDatabase:
    """The application database handle (async client, D31)."""
    return _get_database()


def get_users(
    database: Annotated[AsyncDatabase, Depends(get_database)],
) -> UserRepository:
    return UserRepository(database)


def get_customers(
    database: Annotated[AsyncDatabase, Depends(get_database)],
) -> CustomerRepository:
    return CustomerRepository(database)


def get_audit(
    database: Annotated[AsyncDatabase, Depends(get_database)],
) -> AuditRepository:
    return AuditRepository(database)
