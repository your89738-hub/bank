"""Closed vocabularies shared by the API and the database."""

from enum import StrEnum


class Branch(StrEnum):
    """The four branches. One printed form serves all of them (D27, §6.1)."""

    MEIKTILA = "Meiktila"
    MANDALAY = "Mandalay"
    YANGON = "Yangon"
    NAYPYIDAW = "Naypyidaw"


class AccountType(StrEnum):
    SAVINGS = "Savings"
    CURRENT = "Current"


class UserRole(StrEnum):
    """Account class. `users.role` is the source of the admin bit (D22)."""

    ADMIN = "admin"
    USER = "user"


class RecordStatus(StrEnum):
    """Lifecycle shared by the record-bearing collections."""

    DRAFT = "draft"
    APPROVED = "approved"
    REJECTED = "rejected"


class PipelineStage(StrEnum):
    """Stages of §5, used by `processing_status`."""

    UPLOAD = "upload"
    PREPROCESS = "preprocess"
    EXTRACT = "extract"
    VALIDATE = "validate"
    VERIFY = "verify"
    SAVE = "save"
    RPA = "rpa"


class StageState(StrEnum):
    PENDING = "pending"
    RUNNING = "running"
    DONE = "done"
    FAILED = "failed"


class RpaStatus(StrEnum):
    QUEUED = "queued"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"


class AuditAction(StrEnum):
    LOGIN = "login"
    LOGOUT = "logout"
    UPLOAD = "upload"
    EXTRACT = "extract"
    VERIFY = "verify"
    APPROVE = "approve"
    REJECT = "reject"
    DELETE = "delete"
    USER_MANAGE = "user_manage"
    EXPORT = "export"
    RPA = "rpa"


class ReportKind(StrEnum):
    """The five reports required by A3 (Phase 10, D43)."""

    DAILY_PROCESSING = "daily_processing"
    MONTHLY_PROCESSING = "monthly_processing"
    USER_ACTIVITY = "user_activity"
    EXTRACTION_ACCURACY = "extraction_accuracy"
    RPA_SUCCESS = "rpa_success"


class IssueSeverity(StrEnum):
    """How seriously a Phase 7 validation finding affects the draft."""

    ERROR = "error"
    WARNING = "warning"
