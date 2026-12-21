"""Shared FastAPI dependencies.

Tests override these functions with `app.dependency_overrides`, so no route ever needs a
real database to be exercised.
"""

from __future__ import annotations

from typing import Annotated

from fastapi import Depends
from pymongo.asynchronous.database import AsyncDatabase

from app.core.db import get_database as _get_database
from app.core.storage import StorageBackend
from app.core.storage import get_storage as _get_storage
from app.services.audit import AuditRepository
from app.services.customers import CustomerRepository
from app.services.engine import ExtractionEngine
from app.services.extractions import ExtractionRepository
from app.services.forms import FormRepository
from app.services.gemini_engine import build_extraction_engine
from app.services.report_repository import ReportRepository
from app.services.rpa_logs import RpaRepository
from app.services.training_pool import TrainingPoolRepository
from app.services.users import UserRepository
from app.services.verifications import VerificationRepository


def get_database() -> AsyncDatabase:
    """The application database handle (async client, D31)."""
    return _get_database()


def get_storage() -> StorageBackend:
    """The configured form-image store (local disk or S3/MinIO, D38)."""
    return _get_storage()


def get_users(
    database: Annotated[AsyncDatabase, Depends(get_database)],
) -> UserRepository:
    return UserRepository(database)


def get_customers(
    database: Annotated[AsyncDatabase, Depends(get_database)],
) -> CustomerRepository:
    return CustomerRepository(database)


def get_forms(
    database: Annotated[AsyncDatabase, Depends(get_database)],
) -> FormRepository:
    return FormRepository(database)


def get_extractions(
    database: Annotated[AsyncDatabase, Depends(get_database)],
) -> ExtractionRepository:
    return ExtractionRepository(database)


def get_verifications(
    database: Annotated[AsyncDatabase, Depends(get_database)],
) -> VerificationRepository:
    return VerificationRepository(database)


def get_engine() -> ExtractionEngine:
    """The local AI engine of §5 steps 3–4 (D39/D40); overridden in tests."""
    return build_extraction_engine()


def get_training_pool(
    database: Annotated[AsyncDatabase, Depends(get_database)],
) -> TrainingPoolRepository:
    return TrainingPoolRepository(database)


def get_rpa(
    database: Annotated[AsyncDatabase, Depends(get_database)],
) -> RpaRepository:
    return RpaRepository(database)


def get_reports(
    database: Annotated[AsyncDatabase, Depends(get_database)],
) -> ReportRepository:
    return ReportRepository(database)


def get_audit(
    database: Annotated[AsyncDatabase, Depends(get_database)],
) -> AuditRepository:
    return AuditRepository(database)
