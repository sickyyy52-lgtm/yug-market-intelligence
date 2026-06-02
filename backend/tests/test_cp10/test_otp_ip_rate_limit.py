"""CP10: OTP and auth rate-limiting tests."""
from __future__ import annotations

from unittest.mock import AsyncMock, patch

import pytest


_PW = "TestPass123"


@pytest.mark.asyncio
async def test_signup_allowed_under_limit(client, fake_redis):
    """First signup request from an IP should succeed."""
    r = await client.post(
        "/api/v1/auth/signup",
        json={"email": "ratelimit_test@arthaura.in", "password": _PW},
        headers={"X-Forwarded-For": "10.0.0.1"},
    )
    assert r.status_code == 200


@pytest.mark.asyncio
async def test_otp_rate_limit_blocks_after_5_requests(client, fake_redis):
    """6th signup request within 15 minutes from same IP must return 429."""
    ip = "10.0.0.99"
    for i in range(5):
        r = await client.post(
            "/api/v1/auth/signup",
            json={"email": f"spam{i}@arthaura.in", "password": _PW},
            headers={"X-Forwarded-For": ip},
        )
        assert r.status_code == 200

    r = await client.post(
        "/api/v1/auth/signup",
        json={"email": "overflow@arthaura.in", "password": _PW},
        headers={"X-Forwarded-For": ip},
    )
    assert r.status_code == 429
    assert "Retry-After" in r.headers


@pytest.mark.asyncio
async def test_otp_rate_limit_per_ip(client, fake_redis):
    """Rate limit is per-IP: different IPs are independent."""
    for i in range(5):
        await client.post(
            "/api/v1/auth/signup",
            json={"email": f"a{i}@arthaura.in", "password": _PW},
            headers={"X-Forwarded-For": "10.1.1.1"},
        )

    r = await client.post(
        "/api/v1/auth/signup",
        json={"email": "b@arthaura.in", "password": _PW},
        headers={"X-Forwarded-For": "10.1.1.2"},
    )
    assert r.status_code == 200


@pytest.mark.asyncio
async def test_forgot_password_resend_throttled(client, fake_redis):
    """Reset OTP resend protection remains active for forgot-password."""
    email = "resend@arthaura.in"
    await client.post("/api/v1/auth/signup", json={"email": email, "password": _PW})

    with patch("services.yug_api.routers.auth.otp_remaining_ttl", new=AsyncMock(return_value=580)), \
         patch("services.yug_api.routers.auth.issue_otp", new_callable=AsyncMock):
        r = await client.post(
            "/api/v1/auth/forgot-password",
            json={"email": email},
            headers={"X-Forwarded-For": "10.2.2.2"},
        )
    assert r.status_code == 202
    assert "already sent" in r.json()["message"].lower()
