"""Security response headers (Phase 10, D44).

Applied to every HTTP response from the API, including error responses and file
downloads. Nginx sets the same headers on the static frontend; HSTS is only sent when
the backend runs with `OPENFLOW_ENVIRONMENT=production`, where TLS terminates at the
reverse proxy.
"""

from __future__ import annotations

from collections.abc import Iterable

from starlette.datastructures import MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send

CSP = (
    "default-src 'self'; "
    "base-uri 'self'; "
    "frame-ancestors 'none'; "
    "object-src 'none'; "
    "script-src 'self'; "
    "style-src 'self' 'unsafe-inline'; "
    "img-src 'self' data: blob:; "
    "font-src 'self'; "
    "connect-src 'self'; "
    "form-action 'self'"
)

BASE_HEADERS: tuple[tuple[str, str], ...] = (
    ("X-Content-Type-Options", "nosniff"),
    ("X-Frame-Options", "DENY"),
    ("Referrer-Policy", "no-referrer"),
    ("Permissions-Policy", "camera=(), microphone=(), geolocation=(), payment=(), usb=()"),
    ("Cross-Origin-Opener-Policy", "same-origin"),
    ("Cross-Origin-Resource-Policy", "same-origin"),
    ("Content-Security-Policy", CSP),
)

HSTS = "max-age=31536000; includeSubDomains"


def security_headers(*, production: bool = False) -> Iterable[tuple[str, str]]:
    yield from BASE_HEADERS
    if production:
        yield ("Strict-Transport-Security", HSTS)


class SecurityHeadersMiddleware:
    """Pure-ASGI middleware, so streaming downloads keep their response body intact."""

    def __init__(self, app: ASGIApp, *, production: bool = False) -> None:
        self.app = app
        self._headers = tuple(security_headers(production=production))

    async def __call__(
        self, scope: Scope, receive: Receive, send: Send
    ) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        async def send_with_headers(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                for name, value in self._headers:
                    if name not in headers:
                        headers.append(name, value)
            await send(message)

        await self.app(scope, receive, send_with_headers)


__all__ = ["CSP", "HSTS", "SecurityHeadersMiddleware", "security_headers"]
