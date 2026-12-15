"""Application settings loaded from environment variables and `.env`."""

from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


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

    def require_encryption_key(self) -> None:
        if not self.field_encryption_key:
            raise RuntimeError(
                "OPENFLOW_FIELD_ENCRYPTION_KEY is not configured; see backend/.env"
            )


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
