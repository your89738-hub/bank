"""Security response headers (Phase 10, D44; hardened in D45)."""

from __future__ import annotations

from fastapi import FastAPI
from fastapi.responses import JSONResponse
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
    assert "style-src 'self'" in CSP
    assert "unsafe-inline" not in CSP
    assert "object-src 'none'" in CSP
    # Development/test runs do not send HSTS.
    assert "strict-transport-security" not in response.headers


def test_error_responses_also_receive_security_headers() -> None:
    response = client.get("/api/does-not-exist")

    assert response.status_code == 404
    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.headers["x-frame-options"] == "DENY"


def test_api_responses_get_no_store_without_overwriting_route_header() -> None:
    guarded = FastAPI()
    guarded.add_middleware(SecurityHeadersMiddleware, api_prefix="/api")

    @guarded.get("/api/data")
    def data():
        return {"ok": True}

    @guarded.get("/api/export")
    def export():
        return JSONResponse({"ok": True}, headers={"Cache-Control": "private, max-age=60"})

    @guarded.get("/health")
    def health():
        return {"status": "ok"}

    guarded_client = TestClient(guarded)

    assert guarded_client.get("/api/data").headers["cache-control"] == "no-store"
    assert guarded_client.get("/api/export").headers["cache-control"] == "private, max-age=60"
    assert "cache-control" not in guarded_client.get("/health").headers


def test_production_adds_hsts_and_keeps_existing_headers() -> None:
    guarded = FastAPI()
    guarded.add_middleware(SecurityHeadersMiddleware, production=True)

    @guarded.get("/ping")
    def ping():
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
