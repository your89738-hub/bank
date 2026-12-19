"""Vercel frontend / Render backend deployment configuration (testing setup).

Covers the cross-origin allowlist parsing/validation and browser preflight responses
without needing either hosting service.
"""

from __future__ import annotations

import base64

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.core.security_headers import SecurityHeadersMiddleware
from app.main import add_cors_middleware


def _production(**overrides: object) -> Settings:
    values = {
        "environment": "production",
        "jwt_secret": "a-very-long-random-production-jwt-secret-value",
        "mongodb_uri": "mongodb+srv://cluster.example.net/?retryWrites=true&w=majority",
        "mongodb_user": "openflow-app",
        "mongodb_password": "mongo-secret-password",
        "field_encryption_key": base64.b64encode(b"k" * 32).decode(),
        "redis_url": "redis://:redis-secret@redis:6379/0",
        "storage_backend": "local",
    }
    values.update(overrides)
    return Settings(**values)  # type: ignore[arg-type]


def test_cors_origins_are_trimmed_deduplicated_and_optional() -> None:
    assert Settings(cors_allowed_origins="").cors_origins == []
    settings = Settings(
        cors_allowed_origins=" https://openflow.vercel.app/ , https://preview.vercel.app, https://openflow.vercel.app "
    )
    assert settings.cors_origins == [
        "https://openflow.vercel.app",
        "https://preview.vercel.app",
    ]


def test_production_accepts_https_cors_origin_and_rejects_wildcard_or_http() -> None:
    _production(
        cors_allowed_origins="https://openflow.vercel.app,https://preview.vercel.app"
    ).validate_production()
    with pytest.raises(RuntimeError, match="without wildcards"):
        _production(cors_allowed_origins="*").validate_production()
    with pytest.raises(RuntimeError, match="https://"):
        _production(cors_allowed_origins="http://openflow.vercel.app").validate_production()


def test_cors_preflight_allows_only_configured_origin_and_headers() -> None:
    guarded = FastAPI()
    add_cors_middleware(guarded, ["https://openflow.vercel.app/"])
    guarded.add_middleware(SecurityHeadersMiddleware, api_prefix="/api")

    @guarded.post("/api/forms")
    def upload():
        return {"ok": True}

    client = TestClient(guarded)
    allowed = client.options(
        "/api/forms",
        headers={
            "Origin": "https://openflow.vercel.app",
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "authorization,content-type",
        },
    )
    assert allowed.status_code == 200
    assert allowed.headers["access-control-allow-origin"] == "https://openflow.vercel.app"
    assert "POST" in allowed.headers["access-control-allow-methods"]
    assert "authorization" in allowed.headers["access-control-allow-headers"].lower()
    assert "content-type" in allowed.headers["access-control-allow-headers"].lower()
    assert "access-control-allow-credentials" not in allowed.headers
    assert allowed.headers["x-content-type-options"] == "nosniff"

    disallowed = client.options(
        "/api/forms",
        headers={
            "Origin": "https://evil.example",
            "Access-Control-Request-Method": "POST",
        },
    )
    assert disallowed.status_code == 400
    assert "access-control-allow-origin" not in disallowed.headers

    simple = client.post(
        "/api/forms",
        headers={"Origin": "https://openflow.vercel.app"},
    )
    assert simple.status_code == 200
    assert simple.headers["access-control-allow-origin"] == "https://openflow.vercel.app"
    assert simple.headers["cache-control"] == "no-store"

    foreign = client.post("/api/forms", headers={"Origin": "https://evil.example"})
    assert foreign.status_code == 200
    assert "access-control-allow-origin" not in foreign.headers


def test_cors_helper_is_noop_when_no_origins_are_configured() -> None:
    bare = FastAPI()
    add_cors_middleware(bare, [])
    assert not any(m.cls.__name__ == "CORSMiddleware" for m in bare.user_middleware)
