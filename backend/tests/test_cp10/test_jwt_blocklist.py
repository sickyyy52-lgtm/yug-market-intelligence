"""CP10: JWT JTI blocklist tests."""
from __future__ import annotations

import time

import pytest
import pytest_asyncio


@pytest.mark.asyncio
async def test_block_jti_sets_redis_key(fake_redis):
    from services.yug_api.auth.blocklist import block_jti, is_jti_blocked

    jti = "test-jti-abc123"
    exp = int(time.time()) + 900  # 15 minutes from now
    await block_jti(jti, exp, fake_redis)
    assert await is_jti_blocked(jti, fake_redis)


@pytest.mark.asyncio
async def test_unblocked_jti_returns_false(fake_redis):
    from services.yug_api.auth.blocklist import is_jti_blocked

    assert not await is_jti_blocked("nonexistent-jti", fake_redis)


@pytest.mark.asyncio
async def test_block_jti_with_past_expiry(fake_redis):
    """Blocking a token whose exp is already in the past should not error."""
    from services.yug_api.auth.blocklist import block_jti, is_jti_blocked

    jti = "expired-jti"
    exp = int(time.time()) - 60  # already expired
    # Should not raise — just gracefully no-op (TTL would be ≤ 0)
    await block_jti(jti, exp, fake_redis)
    # May or may not be blocked depending on TTL rounding — just verify no crash


@pytest.mark.asyncio
async def test_logout_blocks_access_token(client, fake_redis):
    """POST /logout must blocklist the access token JTI."""
    from services.yug_api.user_store import upsert_user
    from services.yug_api.auth.jwt import create_access_token
    from services.yug_api.auth.refresh import create_refresh_token
    from services.yug_api.auth.blocklist import is_jti_blocked
    from jose import jwt as jose_jwt

    user = await upsert_user("logout_test@arthaura.in", fake_redis)
    access = create_access_token(user.user_id, user.email)
    refresh = await create_refresh_token(user.user_id, user.email, "beta", [], fake_redis)

    r = await client.post(
        "/api/v1/auth/logout",
        json={"refresh_token": refresh},
        headers={"Authorization": f"Bearer {access}"},
    )
    assert r.status_code == 204

    # Extract jti from access token and verify it's blocked
    from services.yug_api.auth.jwt import _PUBLIC_KEY_PEM, _ALGORITHM
    payload = jose_jwt.decode(access, _PUBLIC_KEY_PEM, algorithms=[_ALGORITHM])
    jti = payload.get("jti")
    assert jti
    assert await is_jti_blocked(jti, fake_redis)


@pytest.mark.asyncio
async def test_blocked_token_returns_401(client, fake_redis):
    """Using a blocklisted access token must return 401."""
    from services.yug_api.user_store import upsert_user
    from services.yug_api.auth.jwt import create_access_token
    from services.yug_api.auth.refresh import create_refresh_token
    from services.yug_api.auth.blocklist import block_jti
    from jose import jwt as jose_jwt

    user = await upsert_user("blocked_user@arthaura.in", fake_redis)
    access = create_access_token(user.user_id, user.email)

    # Manually block the token
    from services.yug_api.auth.jwt import _PUBLIC_KEY_PEM, _ALGORITHM
    payload = jose_jwt.decode(access, _PUBLIC_KEY_PEM, algorithms=[_ALGORITHM])
    await block_jti(payload["jti"], payload["exp"], fake_redis)

    # Attempt to use the blocked token
    r = await client.post(
        "/api/v1/auth/logout",
        json={"refresh_token": "dummy"},
        headers={"Authorization": f"Bearer {access}"},
    )
    assert r.status_code == 401
    assert "revoked" in r.json()["detail"].lower()
