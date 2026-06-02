"""CP12 test fixtures."""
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

    _app.state.redis = fake_redis
    _app.state.umsv_store = UMSVStore(fake_redis)
    _app.state.ws_manager = WebSocketManager()
    _app.state.push_store = PushStore(fake_redis)
    yield _app


@pytest_asyncio.fixture()
async def client(app):
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        yield c


@pytest_asyncio.fixture()
async def admin_headers(fake_redis):
    from services.yug_api.auth.jwt import create_access_token
    token = create_access_token(
        user_id="admin-test",
        email="admin@arthaura.in",
        tier="institutional",
        scope=["signal:read", "brief:read", "planner:read", "understanding:read", "admin:write"],
        ttl=3600,
    )
    return {"Authorization": f"Bearer {token}"}
