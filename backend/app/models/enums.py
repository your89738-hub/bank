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
    CALL = "Call"


class Currency(StrEnum):
    MMK = "MMK"
    FCY = "FCY"


class Gender(StrEnum):
    MALE = "Male"
    FEMALE = "Female"


class MaritalStatus(StrEnum):
    SINGLE = "Single"
    MARRIED = "Married"
    OTHER = "Other"


class Nationality(StrEnum):
    MYANMAR = "Myanmar"
    OTHER = "Other"


class Education(StrEnum):
    UNDERGRADUATE = "Undergraduate"
    GRADUATE = "Graduate"
    POST_GRADUATE = "Post Graduate"
    OTHER = "Other"


class Occupation(StrEnum):
    EMPLOYED = "Employed"
    SELF_EMPLOYED = "Self-employed"
    STUDENT = "Student"
    BUSINESS_PERSON = "Business Person"
    RETIRED = "Retired"
    GOVERNMENT_SERVICE = "Government Service"
    DEPENDENT_HOUSEWIFE = "Dependent/Housewife"
    OTHER = "Other"


class SourceOfIncome(StrEnum):
    SALARY = "Salary"
    COMMISSION = "Commission"
    SALE_OF_ASSET = "Sale of Asset"
    INVESTMENT = "Investment"
    OTHER = "Other"


class EstimatedAnnualIncome(StrEnum):
    LT_1_MIL = "<1 Mil"
    FROM_1_TO_5_MIL = "1-5 Mil"
    FROM_5_TO_10_MIL = "5-10 Mil"
    FROM_10_TO_25_MIL = "10-25 Mil"
    GT_25_MIL = "> 25 Mil"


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
    TRAINING = "training"
    MODEL = "model"


class ReportKind(StrEnum):
    """The five reports required by A3 (Phase 10, D43)."""

    DAILY_PROCESSING = "daily_processing"
    MONTHLY_PROCESSING = "monthly_processing"
    USER_ACTIVITY = "user_activity"
    EXTRACTION_ACCURACY = "extraction_accuracy"
    RPA_SUCCESS = "rpa_success"


class TrainingSampleStatus(StrEnum):
    """Moderation state of a consent-gated training sample (D50)."""

    PENDING = "pending"
    APPROVED = "approved"
    REJECTED = "rejected"


class IssueSeverity(StrEnum):
    """How seriously a Phase 7 validation finding affects the draft."""

    ERROR = "error"
    WARNING = "warning"
