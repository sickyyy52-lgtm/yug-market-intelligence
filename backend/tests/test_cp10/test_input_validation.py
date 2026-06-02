"""CP10: Input validation — schema enforcement at API boundaries."""
from __future__ import annotations

import pytest
import pytest_asyncio


@pytest.mark.asyncio
async def test_invalid_email_rejected(client):
    """signup must reject non-email strings with 422."""
    r = await client.post(
        "/api/v1/auth/signup",
        json={"email": "not-an-email", "password": "TestPass123"},
    )
    assert r.status_code == 422


@pytest.mark.asyncio
async def test_missing_email_rejected(client):
    """signup with missing email field must return 422."""
    r = await client.post("/api/v1/auth/signup", json={"password": "TestPass123"})
    assert r.status_code == 422


@pytest.mark.asyncio
async def test_signup_verify_route_returns_404(client):
    """Removed signup/verify route should stay absent."""
    r = await client.post(
        "/api/v1/auth/signup/verify",
        json={"email": "user@arthaura.in"},
    )
    assert r.status_code == 404


@pytest.mark.asyncio
async def test_login_missing_password(client):
    """login with missing password must return 422."""
    r = await client.post("/api/v1/auth/login", json={"email": "u@arthaura.in"})
    assert r.status_code == 422


@pytest.mark.asyncio
async def test_signup_weak_password_rejected(client):
    """signup with a weak password must return 400 or 422."""
    r = await client.post(
        "/api/v1/auth/signup",
        json={"email": "weak@arthaura.in", "password": "short"},
    )
    assert r.status_code in (400, 422)


@pytest.mark.asyncio
async def test_refresh_missing_token(client):
    """POST /refresh with missing refresh_token must return 422."""
    r = await client.post("/api/v1/auth/refresh", json={})
    assert r.status_code == 422


@pytest.mark.asyncio
async def test_logout_missing_token(client, fake_redis):
    """POST /logout with missing refresh_token must return 422."""
    from services.yug_api.user_store import upsert_user
    from services.yug_api.auth.jwt import create_access_token

    user = await upsert_user("validation_test@arthaura.in", fake_redis)
    access = create_access_token(user.user_id, user.email)

    r = await client.post(
        "/api/v1/auth/logout",
        json={},
        headers={"Authorization": f"Bearer {access}"},
    )
    assert r.status_code == 422


@pytest.mark.asyncio
async def test_no_auth_header_returns_401(client):
    """Protected endpoints without Authorization header return 401."""
    r = await client.post("/api/v1/auth/logout", json={"refresh_token": "x"})
    assert r.status_code == 401


@pytest.mark.asyncio
async def test_malformed_jwt_returns_401(client):
    """Malformed Bearer token returns 401."""
    r = await client.post(
        "/api/v1/auth/logout",
        json={"refresh_token": "x"},
        headers={"Authorization": "Bearer not.a.valid.jwt"},
    )
    assert r.status_code == 401


@pytest.mark.asyncio
async def test_oversized_email_rejected(client):
    """Email field with 1000+ chars must be rejected."""
    long_email = "a" * 500 + "@" + "b" * 400 + ".com"
    r = await client.post(
        "/api/v1/auth/signup",
        json={"email": long_email, "password": "TestPass123"},
    )
    # Either 422 (validation) or 400 — must not be 200/202
    assert r.status_code in (422, 400)
