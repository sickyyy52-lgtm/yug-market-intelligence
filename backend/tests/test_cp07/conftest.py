"""Shared fixtures for CP07 tests."""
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
    """Return a configured FastAPI test app with fake Redis."""
    from services.yug_api.main import app as _app
    from services.yug_api.umsv_store import UMSVStore
    from services.yug_api.websocket_manager import WebSocketManager

    _app.state.redis = fake_redis
    _app.state.umsv_store = UMSVStore(fake_redis)
    _app.state.ws_manager = WebSocketManager()
    yield _app


@pytest_asyncio.fixture()
async def client(app):
    """Async HTTP test client."""
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        yield c


@pytest_asyncio.fixture()
async def auth_tokens(client):
    """Sign up a test user via the real password flow, return tokens."""
    email = "test@arthaura.in"
    password = "TestPass123"

    response = await client.post(
        "/api/v1/auth/signup",
        json={"email": email, "password": password},
    )
    assert response.status_code == 200, response.text
    return response.json()


@pytest_asyncio.fixture()
async def access_token(auth_tokens):
    return auth_tokens["access_token"]


@pytest_asyncio.fixture()
async def auth_headers(access_token):
    return {"Authorization": f"Bearer {access_token}"}
