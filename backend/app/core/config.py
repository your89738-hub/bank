"""Application settings loaded from environment variables and `.env`."""

import base64
from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

_PLACEHOLDER_SECRETS = (
    "change-me",
    "changeme",
    "test-only",
    "placeholder",
    "replace-me",
    "your-secret",
    "dev-secret",
    "example",
)


class Settings(BaseSettings):
    """Runtime configuration. Secrets never have defaults."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_prefix="OPENFLOW_",
        extra="ignore",
    )

    app_name: str = "OpenFlow AI"
    environment: str = "development"
    api_prefix: str = "/api"

    # MongoDB Atlas. Credentials are secrets: they come from `.env` only and are never
    # logged or returned by an endpoint. The URI carries the host and options but no
    # user info, so a password with special characters needs no percent-encoding.
    mongodb_uri: str = ""
    mongodb_user: str = ""
    mongodb_password: str = ""
    mongodb_auth_source: str = "admin"
    mongodb_db: str = "openflow"
    mongodb_timeout_ms: int = 10_000

    def require_mongodb(self) -> None:
        """Fail fast with a clear message instead of a silent empty connection."""
        if not self.mongodb_uri:
            raise RuntimeError("OPENFLOW_MONGODB_URI is not configured; see backend/.env")

    def require_credentials(self) -> None:
        """Credentials are only needed when they are not already inside the URI."""
        if not self.mongodb_user or not self.mongodb_password:
            raise RuntimeError(
                "OPENFLOW_MONGODB_USER and OPENFLOW_MONGODB_PASSWORD are not configured; "
                "see backend/.env"
            )

    # Authentication (Phase 3). Secrets, so no defaults: they come from `.env`.
    jwt_secret: str = ""
    jwt_algorithm: str = "HS256"
    access_token_minutes: int = 60

    # Field-level encryption of customer PII (§4.3, D32). Base64 32-byte key.
    field_encryption_key: str = ""

    def require_jwt_secret(self) -> None:
        if not self.jwt_secret:
            raise RuntimeError("OPENFLOW_JWT_SECRET is not configured; see backend/.env")
        if len(self.jwt_secret.strip()) < 32:
            raise RuntimeError(
                "OPENFLOW_JWT_SECRET must be at least 32 characters; see backend/.env"
            )

    def require_encryption_key(self) -> None:
        if not self.field_encryption_key:
            raise RuntimeError(
                "OPENFLOW_FIELD_ENCRYPTION_KEY is not configured; see backend/.env"
            )

    # File storage (§7, D38). `local` keeps form images on disk so development needs no
    # MinIO; `s3` points the same interface at MinIO or any S3-compatible service.
    storage_backend: str = "local"
    storage_local_dir: str = "var/forms"
    storage_bucket: str = "openflow-forms"
    storage_s3_endpoint: str = ""
    storage_s3_region: str = "us-east-1"
    storage_s3_access_key: str = ""
    storage_s3_secret_key: str = ""

    @property
    def use_s3_storage(self) -> bool:
        return self.storage_backend.strip().lower() == "s3"

    # Redis (Phase 10, D33/D44). When set and the optional `redis` package is installed,
    # login throttling is shared across workers. Empty keeps the in-process throttle.
    redis_url: str = ""
    redis_timeout_seconds: float = 0.5
    login_max_failures: int = 5
    login_window_seconds: int = 900
    # Bound the in-process fail-safe so an attacker cannot grow memory without limit.
    login_max_keys: int = 10_000

    # Processing limits (D45). Extraction runs in a thread pool; a small semaphore keeps
    # concurrent scans from exhausting CPU/memory on one worker. Reports load bounded
    # projections so a wide date range cannot exhaust memory.
    extraction_max_concurrency: int = 2
    report_max_rows: int = 50_000

    # RPA worker (Phase 9, D42). Attempt rows are immutable; a retry appends the next
    # attempt after the backoff. Credentials/URLs for the banking portal live only in
    # the RPA worker environment and are never part of the backend settings.
    rpa_max_attempts: int = 3
    rpa_retry_backoff_seconds: int = 300

    # Local extraction engine (Phase 7, D39/D40). Empty means `<repo>/ai-engine`, resolved
    # relative to this backend package so no build step is needed.
    ai_engine_dir: str = ""

    # Browser origins allowed to call the API from a separately hosted frontend (for
    # example Vercel + Render testing). Comma-separated exact origins; empty keeps the
    # API same-origin only (the local Vite proxy and the production Nginx gateway).
    cors_allowed_origins: str = ""

    @property
    def cors_origins(self) -> list[str]:
        origins = [
            origin.strip().rstrip("/")
            for origin in self.cors_allowed_origins.split(",")
            if origin.strip()
        ]
        return list(dict.fromkeys(origins))

    # Optional Gemini vision assist (D52, bank-authorised amendment of D6/D18/A8).
    # Disabled by default: when enabled it becomes the primary engine and the local
    # engine stays as the fallback unless that is turned off. The key is a secret and
    # only ever comes from the environment/secret store, never the repository.
    gemini_enabled: bool = False
    gemini_api_key: str = ""
    gemini_model: str = ""
    gemini_api_base: str = "https://generativelanguage.googleapis.com/v1beta"
    gemini_timeout_seconds: float = 45.0
    gemini_fallback_local: bool = True
    gemini_max_field_crops: int = 40
    gemini_max_crop_bytes: int = 2_000_000

    def require_gemini(self) -> None:
        """Gemini settings are checked only when the assist is enabled."""
        if not self.gemini_enabled:
            return
        if not self.gemini_api_key.strip():
            raise RuntimeError("OPENFLOW_GEMINI_API_KEY is not configured")
        if not self.gemini_model.strip():
            raise RuntimeError("OPENFLOW_GEMINI_MODEL is not configured")
        if not self.gemini_api_base.strip().startswith("https://"):
            raise RuntimeError("OPENFLOW_GEMINI_API_BASE must use https://")

    # Optional Roboflow-hosted EasyOCR workflow (D53, bank-authorised like D52).
    # Same rules: disabled by default, field crops only, key from the environment only.
    roboflow_enabled: bool = False
    roboflow_api_key: str = ""
    roboflow_workspace: str = ""
    roboflow_workflow_id: str = ""
    roboflow_api_base: str = "https://serverless.roboflow.com"
    roboflow_timeout_seconds: float = 45.0
    roboflow_fallback_local: bool = True
    roboflow_max_field_crops: int = 40
    roboflow_max_crop_bytes: int = 2_000_000

    def require_roboflow(self) -> None:
        if not self.roboflow_enabled:
            return
        if not self.roboflow_api_key.strip():
            raise RuntimeError("OPENFLOW_ROBOFLOW_API_KEY is not configured")
        if not self.roboflow_workspace.strip():
            raise RuntimeError("OPENFLOW_ROBOFLOW_WORKSPACE is not configured")
        if not self.roboflow_workflow_id.strip():
            raise RuntimeError("OPENFLOW_ROBOFLOW_WORKFLOW_ID is not configured")
        if not self.roboflow_api_base.strip().startswith("https://"):
            raise RuntimeError("OPENFLOW_ROBOFLOW_API_BASE must use https://")

    # Consent-gated local training pool (D50). Disabled capture is a global kill switch;
    # retention bounds stored crops; size/count caps protect the database from abuse.
    training_capture_enabled: bool = True
    training_retention_days: int = 180
    training_max_samples_per_form: int = 80
    training_max_crop_bytes: int = 250_000

    @property
    def ai_engine_path(self) -> Path:
        if self.ai_engine_dir.strip():
            return Path(self.ai_engine_dir).expanduser().resolve()
        return Path(__file__).resolve().parents[3] / "ai-engine"

    def require_s3(self) -> None:
        """S3 credentials are secrets, so they only ever come from `.env`."""
        if not self.use_s3_storage:
            return
        missing = [
            name
            for name in ("storage_bucket", "storage_s3_access_key", "storage_s3_secret_key")
            if not getattr(self, name)
        ]
        if missing:
            names = ", ".join(f"OPENFLOW_{name.upper()}" for name in missing)
            raise RuntimeError(f"{names} not configured for S3 storage; see backend/.env")

    def validate_production(self) -> None:
        """Fail fast at startup when production secrets or endpoints are missing.

        Only names and reasons are reported; secret values and the MongoDB URI are never
        included in the exception text.
        """
        if self.environment.strip().lower() != "production":
            return

        problems: list[str] = []

        secret = self.jwt_secret.strip()
        if len(secret) < 32:
            problems.append("OPENFLOW_JWT_SECRET must be at least 32 characters")
        elif any(marker in secret.lower() for marker in _PLACEHOLDER_SECRETS):
            problems.append("OPENFLOW_JWT_SECRET still contains a placeholder value")

        uri = self.mongodb_uri.strip()
        if not uri:
            problems.append("OPENFLOW_MONGODB_URI is not configured")
        elif not uri.startswith(("mongodb://", "mongodb+srv://")):
            problems.append("OPENFLOW_MONGODB_URI must start with mongodb:// or mongodb+srv://")
        elif "<" in uri or ">" in uri or "cluster-host" in uri.lower():
            problems.append("OPENFLOW_MONGODB_URI still contains a placeholder host")
        else:
            _, _, remainder = uri.partition("://")
            authority = remainder.split("/", 1)[0]
            if "@" not in authority and (
                not self.mongodb_user.strip() or not self.mongodb_password
            ):
                problems.append(
                    "OPENFLOW_MONGODB_USER and OPENFLOW_MONGODB_PASSWORD are required "
                    "when the URI has no embedded credentials"
                )

        key = self.field_encryption_key.strip()
        if not key:
            problems.append("OPENFLOW_FIELD_ENCRYPTION_KEY is not configured")
        else:
            try:
                decoded = base64.b64decode(key, validate=True)
            except Exception:  # noqa: BLE001 - report a fixed reason, not decoder text
                problems.append("OPENFLOW_FIELD_ENCRYPTION_KEY is not valid base64")
            else:
                if len(decoded) != 32:
                    problems.append(
                        "OPENFLOW_FIELD_ENCRYPTION_KEY must decode to exactly 32 bytes"
                    )

        redis = self.redis_url.strip()
        if not redis:
            problems.append("OPENFLOW_REDIS_URL is required in production")
        elif not redis.startswith(("redis://", "rediss://")):
            problems.append("OPENFLOW_REDIS_URL must start with redis:// or rediss://")

        if self.use_s3_storage:
            missing = [
                name
                for name in (
                    "storage_bucket",
                    "storage_s3_access_key",
                    "storage_s3_secret_key",
                )
                if not getattr(self, name).strip()
            ]
            if missing:
                names = ", ".join(f"OPENFLOW_{name.upper()}" for name in missing)
                problems.append(f"{names} not configured for S3 storage")

        if self.gemini_enabled and self.roboflow_enabled:
            problems.append(
                "enable only one of OPENFLOW_GEMINI_ENABLED / OPENFLOW_ROBOFLOW_ENABLED"
            )

        if self.roboflow_enabled:
            key = self.roboflow_api_key.strip()
            if not key:
                problems.append("OPENFLOW_ROBOFLOW_API_KEY is not configured")
            elif any(marker in key.lower() for marker in _PLACEHOLDER_SECRETS):
                problems.append("OPENFLOW_ROBOFLOW_API_KEY still contains a placeholder value")
            if not self.roboflow_workspace.strip():
                problems.append("OPENFLOW_ROBOFLOW_WORKSPACE is not configured")
            if not self.roboflow_workflow_id.strip():
                problems.append("OPENFLOW_ROBOFLOW_WORKFLOW_ID is not configured")
            if not self.roboflow_api_base.strip().startswith("https://"):
                problems.append("OPENFLOW_ROBOFLOW_API_BASE must use https://")

        if self.gemini_enabled:
            key = self.gemini_api_key.strip()
            if not key:
                problems.append("OPENFLOW_GEMINI_API_KEY is not configured")
            elif any(marker in key.lower() for marker in _PLACEHOLDER_SECRETS):
                problems.append("OPENFLOW_GEMINI_API_KEY still contains a placeholder value")
            if not self.gemini_model.strip():
                problems.append("OPENFLOW_GEMINI_MODEL is not configured")
            if not self.gemini_api_base.strip().startswith("https://"):
                problems.append("OPENFLOW_GEMINI_API_BASE must use https://")

        for origin in self.cors_origins:
            if "*" in origin:
                problems.append(
                    "OPENFLOW_CORS_ALLOWED_ORIGINS must list exact origins without wildcards"
                )
            elif not origin.startswith("https://"):
                problems.append(
                    "OPENFLOW_CORS_ALLOWED_ORIGINS must use https:// origins in production"
                )

        if problems:
            raise RuntimeError(
                "Invalid production configuration: " + "; ".join(problems)
            )


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
