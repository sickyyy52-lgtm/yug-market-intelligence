"""Fixtures for CP5 observability tests."""
from __future__ import annotations

import pytest_asyncio
from fakeredis.aioredis import FakeRedis
from httpx import ASGITransport, AsyncClient


@pytest_asyncio.fixture()
async def fake_redis():
    redis = FakeRedis(decode_responses=True)
    yield redis
    await redis.aclose()


@pytest_asyncio.fixture()
async def app(fake_redis):
    from services.yug_api.main import app as _app
    from services.yug_api.umsv_store import UMSVStore
    from services.yug_api.websocket_manager import WebSocketManager
    from services.yug_api.push_store import PushStore
    from services.yug_api.signal_stability import configure as cs
    from services.yug_api.historian import configure as ch
    from services.yug_api.greeks import configure_iv_history, configure_oi_tracker
    from services.yug_api.audit import configure_audit
    from services.yug_api.feed_health import configure as cf

    _app.state.redis = fake_redis
    _app.state.umsv_store = UMSVStore(fake_redis)
    _app.state.ws_manager = WebSocketManager()
    _app.state.push_store = PushStore(fake_redis)
    cs(fake_redis); ch(fake_redis)
    configure_iv_history(fake_redis); configure_oi_tracker(fake_redis)
    configure_audit(fake_redis); cf(fake_redis)
    yield _app


@pytest_asyncio.fixture()
async def client(app):
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        yield c


@pytest_asyncio.fixture()
async def auth_headers():
    from services.yug_api.auth.jwt import create_access_token
    token = create_access_token(
        user_id="cp5", email="cp5@test.in", tier="beta",
        scope=["signal:read", "brief:read", "planner:read", "understanding:read"],
        ttl=3600,
    )
    return {"Authorization": f"Bearer {token}"}


@pytest_asyncio.fixture()
async def admin_headers():
    from services.yug_api.auth.jwt import create_access_token
    token = create_access_token(
        user_id="cp5-admin", email="admin@test.in", tier="institutional",
        scope=["signal:read", "brief:read", "planner:read", "understanding:read", "admin:write"],
        ttl=3600,
    )
    return {"Authorization": f"Bearer {token}"}
