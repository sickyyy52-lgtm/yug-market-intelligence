"""CP10: Security headers middleware tests."""
from __future__ import annotations

import pytest
import pytest_asyncio


@pytest.mark.asyncio
async def test_security_headers_present(client):
    """Every response must include OWASP-recommended security headers."""
    r = await client.get("/health")
    assert r.status_code == 200
    assert r.headers["x-content-type-options"] == "nosniff"
    assert r.headers["x-frame-options"] == "DENY"
    assert r.headers["x-xss-protection"] == "0"
    assert r.headers["referrer-policy"] == "strict-origin-when-cross-origin"
    assert "permissions-policy" in r.headers


@pytest.mark.asyncio
async def test_csp_present(client):
    """Content-Security-Policy header must be set."""
    r = await client.get("/health")
    csp = r.headers.get("content-security-policy", "")
    assert "default-src" in csp
    assert "frame-ancestors 'none'" in csp
    assert "base-uri 'self'" in csp
    assert "form-action 'self'" in csp


@pytest.mark.asyncio
async def test_csp_no_unsafe_eval(client):
    """CSP must not include unsafe-eval (allows script injection)."""
    r = await client.get("/health")
    csp = r.headers.get("content-security-policy", "")
    assert "unsafe-eval" not in csp


@pytest.mark.asyncio
async def test_hsts_not_set_over_http(client):
    """HSTS must NOT be set for plain HTTP in development."""
    r = await client.get("/health")
    assert "strict-transport-security" not in r.headers


@pytest.mark.asyncio
async def test_security_headers_on_api_endpoints(client):
    """Security headers apply to API routes, not just root."""
    r = await client.get("/api/v1/auth/google/login")
    # May be 503 (OAuth not configured) but headers should still be present
    assert "x-content-type-options" in r.headers
    assert "content-security-policy" in r.headers


@pytest.mark.asyncio
async def test_x_frame_options_deny(client):
    """X-Frame-Options must be DENY to prevent clickjacking."""
    r = await client.get("/health")
    assert r.headers["x-frame-options"] == "DENY"


@pytest.mark.asyncio
async def test_permissions_policy_restricts_sensors(client):
    """Permissions-Policy must deny camera, microphone, geolocation."""
    r = await client.get("/health")
    pp = r.headers["permissions-policy"]
    assert "camera=()" in pp
    assert "microphone=()" in pp
    assert "geolocation=()" in pp
