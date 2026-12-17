"""Security response headers (Phase 10, D44)."""

from __future__ import annotations

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.core.security_headers import CSP, HSTS, SecurityHeadersMiddleware
from app.main import app

client = TestClient(app)


def test_api_responses_include_security_headers() -> None:
    response = client.get("/health")

    assert response.status_code == 200
    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.headers["x-frame-options"] == "DENY"
    assert response.headers["referrer-policy"] == "no-referrer"
    assert "camera=()" in response.headers["permissions-policy"]
    assert response.headers["cross-origin-opener-policy"] == "same-origin"
    assert response.headers["cross-origin-resource-policy"] == "same-origin"
    assert response.headers["content-security-policy"] == CSP
    assert "frame-ancestors 'none'" in CSP
    assert "script-src 'self'" in CSP
    assert "object-src 'none'" in CSP
    # Development/test runs do not send HSTS.
    assert "strict-transport-security" not in response.headers


def test_error_responses_also_receive_security_headers() -> None:
    response = client.get("/api/does-not-exist")

    assert response.status_code == 404
    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.headers["x-frame-options"] == "DENY"


def test_production_adds_hsts_and_keeps_existing_headers() -> None:
    guarded = FastAPI()
    guarded.add_middleware(SecurityHeadersMiddleware, production=True)

    @guarded.get("/ping")
    def ping():
        from fastapi.responses import JSONResponse

        return JSONResponse(
            {"pong": True},
            headers={"X-Custom": "kept", "X-Frame-Options": "SAMEORIGIN"},
        )

    production = TestClient(guarded)
    response = production.get("/ping")

    assert response.status_code == 200
    assert response.headers["strict-transport-security"] == HSTS
    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.headers["x-custom"] == "kept"
    # A header set explicitly by the route is not duplicated or overwritten.
    assert response.headers["x-frame-options"] == "SAMEORIGIN"
