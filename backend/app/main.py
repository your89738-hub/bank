"""FastAPI application entry point."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, status
from fastapi.responses import JSONResponse

from app.api.audit import router as audit_router
from app.api.auth import router as auth_router
from app.api.customers import router as customers_router
from app.api.dashboard import router as dashboard_router
from app.api.forms import router as forms_router
from app.api.reports import router as reports_router
from app.api.rpa import router as rpa_router
from app.api.users import router as users_router
from app.api.verifications import router as verifications_router
from app.core.config import settings
from app.core.db import close_async_client, ping
from app.core.security_headers import SecurityHeadersMiddleware
from app.core.throttle import login_throttle


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    """The MongoDB client is created lazily, so startup needs no database."""
    yield
    await login_throttle.aclose()
    await close_async_client()


app = FastAPI(title=settings.app_name, version="0.1.0", lifespan=lifespan)
app.add_middleware(
    SecurityHeadersMiddleware,
    production=settings.environment.strip().lower() == "production",
)

app.include_router(auth_router, prefix=settings.api_prefix)
app.include_router(dashboard_router, prefix=settings.api_prefix)
app.include_router(customers_router, prefix=settings.api_prefix)
app.include_router(forms_router, prefix=settings.api_prefix)
app.include_router(verifications_router, prefix=settings.api_prefix)
app.include_router(rpa_router, prefix=settings.api_prefix)
app.include_router(reports_router, prefix=settings.api_prefix)
app.include_router(users_router, prefix=settings.api_prefix)
app.include_router(audit_router, prefix=settings.api_prefix)


@app.get("/health", tags=["system"])
def health() -> dict[str, str]:
    """Liveness probe used by the frontend and by deployment checks."""
    return {"status": "ok", "service": settings.app_name}


@app.get("/health/db", tags=["system"])
async def health_db() -> JSONResponse:
    """Readiness probe for MongoDB Atlas. Never returns the connection string."""
    try:
        await ping()
    except Exception as exc:  # noqa: BLE001
        return JSONResponse(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            content={
                "status": "unavailable",
                "database": settings.mongodb_db,
                "error": type(exc).__name__,
            },
        )
    return JSONResponse(
        content={"status": "ok", "database": settings.mongodb_db},
    )
