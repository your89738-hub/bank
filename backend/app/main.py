"""FastAPI application entry point."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.api.audit import router as audit_router
from app.api.auth import router as auth_router
from app.api.customers import router as customers_router
from app.api.dashboard import router as dashboard_router
from app.api.forms import router as forms_router
from app.api.reports import router as reports_router
from app.api.rpa import router as rpa_router
from app.api.training import router as training_router
from app.api.users import router as users_router
from app.api.verifications import router as verifications_router
from app.core.config import settings
from app.core.db import close_async_client, ping
from app.core.security_headers import SecurityHeadersMiddleware
from app.core.throttle import login_throttle

_PRODUCTION = settings.environment.strip().lower() == "production"

CORS_METHODS = ["GET", "POST", "DELETE", "PATCH", "OPTIONS"]
CORS_HEADERS = ["Authorization", "Content-Type"]
CORS_EXPOSE_HEADERS = ["Content-Disposition", "Cache-Control"]


def add_cors_middleware(application: FastAPI, origins: list[str]) -> None:
    """Allow an explicitly configured browser origin (e.g. a Vercel frontend).

    Credentials are not enabled: the app sends a bearer token in the Authorization
    header rather than a cookie, and exact origins avoid wildcard exposure.
    """
    normalized = list(dict.fromkeys(origin.strip().rstrip("/") for origin in origins if origin.strip()))
    if not normalized:
        return
    application.add_middleware(
        CORSMiddleware,
        allow_origins=normalized,
        allow_credentials=False,
        allow_methods=CORS_METHODS,
        allow_headers=CORS_HEADERS,
        expose_headers=CORS_EXPOSE_HEADERS,
        max_age=600,
    )


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    """The MongoDB client is created lazily, so startup needs no database."""
    settings.validate_production()
    yield
    await login_throttle.aclose()
    await close_async_client()


# Interactive docs expose the full route/schema surface; production keeps them closed.
app = FastAPI(
    title=settings.app_name,
    version="0.1.0",
    lifespan=lifespan,
    docs_url=None if _PRODUCTION else "/docs",
    redoc_url=None if _PRODUCTION else "/redoc",
    openapi_url=None if _PRODUCTION else "/openapi.json",
)
add_cors_middleware(app, settings.cors_origins)
app.add_middleware(
    SecurityHeadersMiddleware,
    production=_PRODUCTION,
    api_prefix=settings.api_prefix,
)

app.include_router(auth_router, prefix=settings.api_prefix)
app.include_router(dashboard_router, prefix=settings.api_prefix)
app.include_router(customers_router, prefix=settings.api_prefix)
app.include_router(forms_router, prefix=settings.api_prefix)
app.include_router(verifications_router, prefix=settings.api_prefix)
app.include_router(rpa_router, prefix=settings.api_prefix)
app.include_router(reports_router, prefix=settings.api_prefix)
app.include_router(users_router, prefix=settings.api_prefix)
app.include_router(training_router, prefix=settings.api_prefix)
app.include_router(audit_router, prefix=settings.api_prefix)


@app.get("/health", tags=["system"])
def health() -> dict[str, str]:
    """Liveness probe used by the frontend and by deployment checks."""
    return {"status": "ok", "service": settings.app_name}


def _ai_health() -> dict[str, object]:
    """Count-only AI readiness: active handwriting model, vocabulary and runtime."""
    import importlib.util

    from app.services.engine import load_local_extract_form

    load_local_extract_form(settings.ai_engine_path)
    from pipeline import ENGINE_VERSION
    from pipeline.handwriting_onnx import OnnxVocabulary
    from pipeline.model_registry import active_model_name, resolve_active_model

    path, entry = resolve_active_model("handwriting")
    name = active_model_name("handwriting")
    if path.suffix.lower() == ".onnx":
        vocabulary = OnnxVocabulary.load(entry["vocabulary_path"])
        onnxruntime_ready = importlib.util.find_spec("onnxruntime") is not None
        handwriting = {
            "model": name,
            "version": vocabulary.version,
            "format": "onnx",
            "preprocess": vocabulary.preprocess,
            "vocabulary_size": len(vocabulary.vocabulary),
            "onnxruntime": onnxruntime_ready,
        }
        status_value = "ok" if onnxruntime_ready else "unavailable"
    else:
        handwriting = {
            "model": name,
            "version": str(entry.get("version", "")),
            "format": "npz",
        }
        status_value = "ok"
    return {
        "status": status_value,
        "engine_version": ENGINE_VERSION,
        "handwriting": handwriting,
    }


@app.get("/health/ai", tags=["system"])
def health_ai() -> JSONResponse:
    """Readiness probe for the local AI engine and active handwriting model."""
    try:
        payload = _ai_health()
    except Exception:  # noqa: BLE001 - readiness must not leak paths/details
        return JSONResponse(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            content={"status": "unavailable"},
        )
    code = 200 if payload.get("status") == "ok" else status.HTTP_503_SERVICE_UNAVAILABLE
    return JSONResponse(status_code=code, content=payload)


@app.get("/health/db", tags=["system"])
async def health_db() -> JSONResponse:
    """Readiness probe for MongoDB Atlas. Never returns the connection string."""
    try:
        await ping()
    except Exception:  # noqa: BLE001 - readiness must not leak connection details
        return JSONResponse(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            content={"status": "unavailable"},
        )
    return JSONResponse(content={"status": "ok"})
