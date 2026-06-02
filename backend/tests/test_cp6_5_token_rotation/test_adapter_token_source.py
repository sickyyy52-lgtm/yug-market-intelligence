"""CP6.5 — _DhanWSAdapter reads token from store on each connect."""
from __future__ import annotations

import os

import pytest


@pytest.mark.asyncio
async def test_current_token_returns_redis_value(token_store):
    from services.yug_api.feed_consumer import _DhanWSAdapter

    os.environ["DHAN_CLIENT_ID"] = "test-client"
    await token_store.set_token("redis-fresh-token", set_by="admin")

    adapter = _DhanWSAdapter()
    token = await adapter._current_token()
    assert token == "redis-fresh-token"


@pytest.mark.asyncio
async def test_current_token_falls_back_to_env(token_store, monkeypatch):
    from services.yug_api.feed_consumer import _DhanWSAdapter

    monkeypatch.setenv("DHAN_CLIENT_ID", "test-client")
    monkeypatch.setenv("DHAN_ACCESS_TOKEN", "env-fallback-token")
    # Redis has nothing → env wins
    adapter = _DhanWSAdapter()
    token = await adapter._current_token()
    assert token == "env-fallback-token"


@pytest.mark.asyncio
async def test_connect_returns_false_when_no_token(token_store, monkeypatch):
    """Adapter must NOT attempt a WS connection when no token is available."""
    from services.yug_api.feed_consumer import _DhanWSAdapter

    monkeypatch.setenv("DHAN_CLIENT_ID", "test-client")
    monkeypatch.delenv("DHAN_ACCESS_TOKEN", raising=False)

    adapter = _DhanWSAdapter()
    connected = await adapter._connect()
    assert connected is False
    assert adapter._ws is None
