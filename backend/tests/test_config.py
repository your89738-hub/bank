"""Production configuration validation (D45)."""

from __future__ import annotations

import base64

import pytest

from app.core.config import Settings

VALID_PRODUCTION = {
    "environment": "production",
    "jwt_secret": "a-very-long-random-production-jwt-secret-value",
    "mongodb_uri": "mongodb+srv://cluster.example.net/?retryWrites=true&w=majority",
    "mongodb_user": "openflow-app",
    "mongodb_password": "mongo-secret-password",
    "field_encryption_key": base64.b64encode(b"k" * 32).decode(),
    "redis_url": "redis://:redis-secret@redis:6379/0",
    "storage_backend": "s3",
    "storage_bucket": "openflow-forms",
    "storage_s3_access_key": "s3-access-key",
    "storage_s3_secret_key": "s3-secret-key",
}


def production(**overrides: object) -> Settings:
    return Settings(**{**VALID_PRODUCTION, **overrides})  # type: ignore[arg-type]


def test_non_production_environment_skips_production_validation() -> None:
    Settings(environment="development").validate_production()


def test_complete_production_configuration_passes() -> None:
    production().validate_production()


def test_production_validation_reports_every_problem_without_leaking_secrets() -> None:
    settings = production(
        jwt_secret="short",
        mongodb_uri="mongodb+srv://<cluster-host>/?retryWrites=true",
        mongodb_user="",
        mongodb_password="",
        field_encryption_key="c2hvcnQ=",
        redis_url="",
        storage_s3_access_key="",
        storage_s3_secret_key="",
    )

    with pytest.raises(RuntimeError) as excinfo:
        settings.validate_production()

    message = str(excinfo.value)
    assert "OPENFLOW_JWT_SECRET must be at least 32 characters" in message
    assert "OPENFLOW_MONGODB_URI still contains a placeholder host" in message
    assert "OPENFLOW_FIELD_ENCRYPTION_KEY must decode to exactly 32 bytes" in message
    assert "OPENFLOW_REDIS_URL is required in production" in message
    assert "OPENFLOW_STORAGE_S3_ACCESS_KEY" in message
    assert "OPENFLOW_STORAGE_S3_SECRET_KEY" in message
    # Values never appear in the error text.
    assert "short" not in message.replace("must be at least 32 characters", "")
    assert "c2hvcnQ=" not in message
    assert "mongo-secret-password" not in message
    assert "redis-secret" not in message


def test_production_rejects_placeholder_jwt_and_invalid_key_encoding() -> None:
    with pytest.raises(RuntimeError, match="placeholder"):
        production(jwt_secret="change-me-" + "x" * 40).validate_production()

    with pytest.raises(RuntimeError, match="not valid base64"):
        production(field_encryption_key="not base64!").validate_production()


def test_production_requires_mongodb_credentials_when_uri_has_none() -> None:
    with pytest.raises(RuntimeError, match="MONGODB_USER"):
        production(mongodb_user="", mongodb_password="").validate_production()

    # Embedded credentials are an accepted alternative to the separate variables.
    production(
        mongodb_uri="mongodb+srv://user:pass@cluster.example.net/openflow",
        mongodb_user="",
        mongodb_password="",
    ).validate_production()


def test_production_requires_s3_credentials_only_for_s3_storage() -> None:
    production(
        storage_backend="local",
        storage_s3_access_key="",
        storage_s3_secret_key="",
    ).validate_production()

    with pytest.raises(RuntimeError, match="S3"):
        production(storage_s3_access_key="").validate_production()


def test_require_jwt_secret_rejects_a_short_secret() -> None:
    with pytest.raises(RuntimeError, match="at least 32"):
        Settings(jwt_secret="too-short").require_jwt_secret()
