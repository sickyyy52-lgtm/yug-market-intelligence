"""Security headers middleware — OWASP-recommended HTTP response headers.

Headers added to every response:

  X-Content-Type-Options: nosniff
      Prevents MIME-type sniffing.

  X-Frame-Options: DENY
      Blocks clickjacking via iframes.

  X-XSS-Protection: 0
      Disables legacy browser XSS filter (CSP is the correct mechanism).

  Referrer-Policy: strict-origin-when-cross-origin
      Limits referrer information on cross-origin requests.

  Permissions-Policy: camera=(), microphone=(), geolocation=()
      Opt out of powerful features not used by this app.

  Content-Security-Policy:
      Restricts resource origins. Allows:
        - 'self' scripts/styles (React bundle is same-origin)
        - 'unsafe-inline' styles  (Tailwind injects inline styles at runtime)
        - wss: / ws:  for WebSocket connections
        - https://fonts.gstatic.com for web fonts
        - 'none' for frame-ancestors (replaces X-Frame-Options in modern browsers)

  Strict-Transport-Security: (HTTPS only)
      Forces HTTPS for 1 year including subdomains.
"""
from __future__ import annotations

import os

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import Response

_ENV = os.getenv("ENVIRONMENT", "development")

def _build_csp(directives: dict[str, str]) -> str:
    return "; ".join(f"{directive} {value}" for directive, value in directives.items())


_BASE_CSP_DIRECTIVES = {
    "default-src": "'self'",
    "script-src": "'self' 'unsafe-inline'",
    "style-src": "'self' 'unsafe-inline'",
    "connect-src": "'self' wss: ws:",
    "img-src": "'self' data:",
    "font-src": "'self' https://fonts.gstatic.com",
    "frame-ancestors": "'none'",
    "base-uri": "'self'",
    "form-action": "'self'",
}

_DOCS_CSP_DIRECTIVES = {
    **_BASE_CSP_DIRECTIVES,
    "script-src": "'self' 'unsafe-inline' https://cdn.jsdelivr.net https://unpkg.com",
    "style-src": "'self' 'unsafe-inline' https://cdn.jsdelivr.net https://fonts.googleapis.com https://unpkg.com",
    "img-src": "'self' data: https://fastapi.tiangolo.com",
}

_CSP = _build_csp(_BASE_CSP_DIRECTIVES)
_DOCS_CSP = _build_csp(_DOCS_CSP_DIRECTIVES)
_DOCS_PATHS = frozenset(("/docs", "/redoc", "/docs/oauth2-redirect"))

_SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "X-XSS-Protection": "0",
    "Referrer-Policy": "strict-origin-when-cross-origin",
    "Permissions-Policy": "camera=(), microphone=(), geolocation=()",
    "Content-Security-Policy": _CSP,
}

# Only set HSTS in production (breaks local dev with self-signed certs)
_HSTS = "max-age=31536000; includeSubDomains; preload"


class SecurityHeadersMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next) -> Response:
        response = await call_next(request)
        for header, value in _SECURITY_HEADERS.items():
            response.headers[header] = value
        if _ENV != "production" and request.url.path in _DOCS_PATHS:
            response.headers["Content-Security-Policy"] = _DOCS_CSP
        if _ENV == "production" or request.url.scheme == "https":
            response.headers["Strict-Transport-Security"] = _HSTS
        return response
