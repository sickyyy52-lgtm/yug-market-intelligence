"""Test fixtures for admin / news / live-Greeks."""
from __future__ import annotations

import pytest_asyncio
from fakeredis.aioredis import FakeRedis
from httpx import ASGITransport, AsyncClient


@pytest_asyncio.fixture()
async def fake_redis():
    r = FakeRedis(decode_responses=True)
    yield r
    await r.aclose()


@pytest_asyncio.fixture()
async def app(fake_redis):
    from services.yug_api.main import app as _app
    from services.yug_api.umsv_store import UMSVStore
    from services.yug_api.websocket_manager import WebSocketManager
    from services.yug_api.push_store import PushStore
    from services.yug_api import dhan_token_store as dts

    dts.configure(fake_redis)
    _app.state.redis = fake_redis
    _app.state.umsv_store = UMSVStore(fake_redis)
    _app.state.ws_manager = WebSocketManager()
    _app.state.push_store = PushStore(fake_redis)
    if hasattr(_app.state, "feed_consumer"):
        delattr(_app.state, "feed_consumer")
    yield _app
    dts._INSTANCE = None


@pytest_asyncio.fixture()
async def client(app):
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        yield c


@pytest_asyncio.fixture()
async def admin_user_headers(fake_redis):
    """Logs in as the configured admin email — no special scope needed."""
    from services.yug_api.admin_identity import admin_email
    from services.yug_api.auth.jwt import create_access_token
    from services.yug_api.auth.passwords import hash_password
    from services.yug_api.user_store import create_user, get_user_by_email

    email = admin_email()
    if not await get_user_by_email(email, fake_redis):
        await create_user(
            email=email,
            password_hash=hash_password("AdminTestPwd123!"),
            redis=fake_redis,
            tier="institutional",
            email_verified=True,
        )
    user = await get_user_by_email(email, fake_redis)
    token = create_access_token(user.user_id, user.email, tier="institutional")
    return {"Authorization": f"Bearer {token}"}


@pytest_asyncio.fixture()
async def normal_user_headers(fake_redis):
    from services.yug_api.auth.jwt import create_access_token
    from services.yug_api.user_store import upsert_user
    user = await upsert_user("normal_user@arthaura.in", fake_redis, tier="beta")
    token = create_access_token(user.user_id, user.email, tier="beta")
    return {"Authorization": f"Bearer {token}"}
