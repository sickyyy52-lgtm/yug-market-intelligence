"""CP12: Analytics event tracker tests."""
from __future__ import annotations

import pytest


@pytest.mark.asyncio
async def test_track_increments_total(fake_redis):
    from services.yug_api.analytics import track, total_counts

    await track("login", "user-1", fake_redis)
    await track("login", "user-2", fake_redis)
    await track("signal_viewed", "user-1", fake_redis)

    totals = await total_counts(fake_redis)
    assert totals.get("login", 0) == 2
    assert totals.get("signal_viewed", 0) == 1


@pytest.mark.asyncio
async def test_track_deduplicates_per_day(fake_redis):
    """Same user tracked twice for same event on same day = 1 unique user."""
    from services.yug_api.analytics import track, daily_counts

    await track("brief_opened", "user-x", fake_redis)
    await track("brief_opened", "user-x", fake_redis)  # duplicate
    await track("brief_opened", "user-y", fake_redis)

    counts = await daily_counts(fake_redis)
    # user-x and user-y — sorted set deduplicates by member (user_id)
    assert counts.get("brief_opened", 0) == 2


@pytest.mark.asyncio
async def test_track_never_raises(fake_redis):
    """Analytics errors must never propagate to callers."""
    from services.yug_api.analytics import track

    # Pass a broken redis that raises on execute
    class BrokenRedis:
        def pipeline(self):
            class P:
                def zadd(self, *a, **kw): pass
                def expire(self, *a, **kw): pass
                def incr(self, *a, **kw): pass
                async def execute(self): raise RuntimeError("Redis down")
            return P()

    # Should not raise
    await track("test_event", "user-1", BrokenRedis())


@pytest.mark.asyncio
async def test_login_tracked_on_password_login(client, fake_redis):
    """Successful password login emits a 'login' analytics event."""
    from services.yug_api.analytics import total_counts
    from services.yug_api.auth.passwords import hash_password
    from services.yug_api.user_store import create_user

    email = "analytics@arthaura.in"
    password = "TestPass123"
    await create_user(email, hash_password(password), fake_redis, email_verified=True)

    r = await client.post(
        "/api/v1/auth/login",
        json={"email": email, "password": password},
    )
    assert r.status_code == 200, r.text

    totals = await total_counts(fake_redis)
    assert totals.get("login", 0) >= 1


@pytest.mark.asyncio
async def test_admin_analytics_today(client, admin_headers, fake_redis):
    """GET /admin/analytics/today returns event counts."""
    from services.yug_api.analytics import track
    await track("signal_viewed", "user-abc", fake_redis)

    r = await client.get("/api/v1/admin/analytics/today", headers=admin_headers)
    assert r.status_code == 200
    assert "counts" in r.json()


@pytest.mark.asyncio
async def test_admin_analytics_totals(client, admin_headers, fake_redis):
    """GET /admin/analytics/totals returns all-time counts."""
    from services.yug_api.analytics import track
    await track("login", "user-def", fake_redis)

    r = await client.get("/api/v1/admin/analytics/totals", headers=admin_headers)
    assert r.status_code == 200
    counts = r.json()["counts"]
    assert counts.get("login", 0) >= 1
