"""Fixtures for CP7 insights tests."""
from __future__ import annotations

import pytest_asyncio
from fakeredis.aioredis import FakeRedis


@pytest_asyncio.fixture()
async def fake_redis():
    r = FakeRedis(decode_responses=True)
    yield r
    await r.aclose()


@pytest_asyncio.fixture()
async def umsv_store(fake_redis):
    from services.yug_api.umsv_store import UMSVStore
    yield UMSVStore(fake_redis)
