"""CP6.5 test fixtures — Dhan token rotation."""
from __future__ import annotations

import pytest
import pytest_asyncio
from fakeredis.aioredis import FakeRedis
from httpx import ASGITransport, AsyncClient


@pytest_asyncio.fixture()
async def fake_redis():
    redis = FakeRedis(decode_responses=True)
    yield redis
    await redis.aclose()


@pytest_asyncio.fixture()
async def token_store(fake_redis):
    from services.yug_api import dhan_token_store as dts
    dts.configure(fake_redis)
    yield dts.get_store()
    dts._INSTANCE = None  # reset module singleton between tests


@pytest_asyncio.fixture()
async def app(fake_redis, token_store):
    from services.yug_api.main import app as _app
    from services.yug_api.umsv_store import UMSVStore
    from services.yug_api.websocket_manager import WebSocketManager
    from services.yug_api.push_store import PushStore

    _app.state.redis = fake_redis
    _app.state.umsv_store = UMSVStore(fake_redis)
    _app.state.ws_manager = WebSocketManager()
    _app.state.push_store = PushStore(fake_redis)
    if hasattr(_app.state, "feed_consumer"):
        delattr(_app.state, "feed_consumer")
    yield _app


@pytest_asyncio.fixture()
async def client(app):
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        yield c


@pytest_asyncio.fixture()
async def admin_headers(fake_redis):
    from services.yug_api.user_store import upsert_user
    from services.yug_api.auth.jwt import create_access_token

    user = await upsert_user("admin_cp6_5@arthaura.in", fake_redis, tier="institutional")
    token = create_access_token(
        user.user_id, user.email, tier="institutional",
        scope=["beta:read", "beta:write", "admin:write"],
    )
    return {"Authorization": f"Bearer {token}"}


@pytest_asyncio.fixture()
async def non_admin_headers(fake_redis):
    from services.yug_api.user_store import upsert_user
    from services.yug_api.auth.jwt import create_access_token

    user = await upsert_user("user_cp6_5@arthaura.in", fake_redis, tier="beta")
    token = create_access_token(user.user_id, user.email, tier="beta")  # default scopes only
    return {"Authorization": f"Bearer {token}"}
