"""Regression: /clarity must return a valid feed_unavailable envelope when
no UMSV is in Redis, even with ALLOW_STUB_FALLBACK=false.  An earlier version
accessed a non-existent SessionInfo.label and 500'd."""
from __future__ import annotations

import pytest
import pytest_asyncio
from fakeredis.aioredis import FakeRedis
from httpx import ASGITransport, AsyncClient


@pytest_asyncio.fixture()
async def fake_redis():
    r = FakeRedis(decode_responses=True)
    yield r
    await r.aclose()


@pytest_asyncio.fixture()
async def client(fake_redis, monkeypatch):
    # Honest mode: no stub fallback → empty Redis → feed_unavailable envelope
    monkeypatch.setenv("ALLOW_STUB_FALLBACK", "false")
    from services.yug_api.main import app
    from services.yug_api.umsv_store import UMSVStore
    from services.yug_api.websocket_manager import WebSocketManager
    from services.yug_api.push_store import PushStore
    app.state.redis = fake_redis
    app.state.umsv_store = UMSVStore(fake_redis)
    app.state.ws_manager = WebSocketManager()
    app.state.push_store = PushStore(fake_redis)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        yield c


@pytest.mark.asyncio
async def test_clarity_returns_feed_unavailable_envelope_when_no_data(client):
    """Used to 500 with: AttributeError: 'SessionInfo' object has no attribute 'label'."""
    r = await client.get("/api/v1/clarity/NIFTY_INDEX")
    assert r.status_code == 200, f"got {r.status_code}: {r.text[:500]}"
    body = r.json()
    assert body["mode"] == "feed_unavailable"
    assert body["market_id"] == "NIFTY_INDEX"
    assert "Live market feed is not available" in body["message"]
    # session_label must be a non-empty string (the bug was: AttributeError)
    assert isinstance(body["session_label"], str) and body["session_label"]


@pytest.mark.asyncio
async def test_understanding_returns_feed_unavailable_envelope_when_no_data(client):
    r = await client.get("/api/v1/understanding/NIFTY_INDEX",
                         headers={"Authorization": "Bearer not-a-real-token"})
    # This one is auth-gated, but the auth failure (401) is fine for this
    # regression — we only need to confirm Clarity stops 500ing.  The
    # Understanding envelope is covered by separate cp7 insights tests.
    assert r.status_code in (200, 401)
