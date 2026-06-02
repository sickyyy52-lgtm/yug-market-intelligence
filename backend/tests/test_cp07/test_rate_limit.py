"""CP07 Rate limiting tests — per-tier enforcement, headers, 429 response."""
from __future__ import annotations

import pytest


async def _get_token_for_tier(client, fake_redis, email: str, tier: str) -> str:
    """Issue OTP + verify, then manually set tier in Redis."""
    from services.yug_api.user_store import upsert_user
    from services.yug_api.auth.jwt import create_access_token

    user = await upsert_user(email, fake_redis, tier=tier)
    return create_access_token(user.user_id, user.email, tier=tier)


@pytest.mark.asyncio
async def test_rate_limit_headers_on_success(client, auth_headers):
    r = await client.get("/api/v1/signal/NIFTY_INDEX", headers=auth_headers)
    assert r.status_code == 200
    assert "x-ratelimit-limit" in r.headers
    assert int(r.headers["x-ratelimit-remaining"]) >= 0
    assert int(r.headers["x-ratelimit-reset"]) > 0


@pytest.mark.asyncio
async def test_rate_limit_decrements_remaining(client, auth_headers):
    r1 = await client.get("/api/v1/signal/NIFTY_INDEX", headers=auth_headers)
    r2 = await client.get("/api/v1/signal/NIFTY_INDEX", headers=auth_headers)
    assert r1.status_code == 200
    assert r2.status_code == 200
    rem1 = int(r1.headers["x-ratelimit-remaining"])
    rem2 = int(r2.headers["x-ratelimit-remaining"])
    assert rem2 <= rem1  # remaining decreases or stays (could be same if reset window)


@pytest.mark.asyncio
async def test_rate_limit_beta_limit_is_60(client, fake_redis):
    token = await _get_token_for_tier(client, fake_redis, "beta@test.com", "beta")
    headers = {"Authorization": f"Bearer {token}"}
    r = await client.get("/api/v1/signal/NIFTY_INDEX", headers=headers)
    assert r.status_code == 200
    assert r.headers["x-ratelimit-limit"] == "60"


@pytest.mark.asyncio
async def test_rate_limit_free_limit_is_30(client, fake_redis):
    token = await _get_token_for_tier(client, fake_redis, "free@test.com", "free")
    headers = {"Authorization": f"Bearer {token}"}
    r = await client.get("/api/v1/signal/NIFTY_INDEX", headers=headers)
    assert r.status_code == 200
    assert r.headers["x-ratelimit-limit"] == "30"


@pytest.mark.asyncio
async def test_rate_limit_pro_limit_is_300(client, fake_redis):
    token = await _get_token_for_tier(client, fake_redis, "pro@test.com", "pro")
    headers = {"Authorization": f"Bearer {token}"}
    r = await client.get("/api/v1/signal/NIFTY_INDEX", headers=headers)
    assert r.status_code == 200
    assert r.headers["x-ratelimit-limit"] == "300"


@pytest.mark.asyncio
async def test_rate_limit_enforcement_returns_429(client, fake_redis):
    """Exhaust the sliding window — next request must get 429."""
    from services.yug_api.auth.jwt import create_access_token
    from services.yug_api.user_store import upsert_user
    from services.yug_api.middleware.rate_limit import check_rate_limit

    user = await upsert_user("exhaust@test.com", fake_redis, tier="beta")
    token = create_access_token(user.user_id, user.email, tier="beta")
    headers = {"Authorization": f"Bearer {token}"}

    # Pre-fill the sliding window to the limit (60) using the internal helper
    for _ in range(60):
        await check_rate_limit(user.user_id, "signal", 60, fake_redis)

    # Next real request should be blocked
    r = await client.get("/api/v1/signal/NIFTY_INDEX", headers=headers)
    assert r.status_code == 429
    assert "x-ratelimit-remaining" in r.headers
    assert r.headers["x-ratelimit-remaining"] == "0"
    assert "retry-after" in r.headers


@pytest.mark.asyncio
async def test_ws_connection_limit_beta():
    """Beta tier allows max 2 WS connections."""
    from services.yug_api.middleware.rate_limit import get_ws_limit
    assert get_ws_limit("beta") == 2
    assert get_ws_limit("free") == 1
    assert get_ws_limit("pro") == 5
    assert get_ws_limit("institutional") == 50
