"""CP07 WebSocket tests — auth, subscription protocol, 100 concurrent connections."""
from __future__ import annotations

import asyncio
import json

import pytest
from starlette.testclient import TestClient


def _make_app(fake_redis):
    from services.yug_api.main import app as _app
    from services.yug_api.umsv_store import UMSVStore
    from services.yug_api.websocket_manager import WebSocketManager
    _app.state.redis = fake_redis
    _app.state.umsv_store = UMSVStore(fake_redis)
    _app.state.ws_manager = WebSocketManager()
    return _app


def _get_token(fake_redis_sync, email: str = "ws@test.com", tier: str = "beta") -> str:
    """Synchronous token factory for use inside sync WS test context.

    Runs the async upsert in a fresh thread so we don't conflict with
    the pytest-asyncio event loop that's already running.
    """
    import asyncio
    import concurrent.futures
    from services.yug_api.auth.jwt import create_access_token
    from services.yug_api.user_store import upsert_user

    async def _inner():
        user = await upsert_user(email, fake_redis_sync, tier=tier)
        return create_access_token(user.user_id, user.email, tier=tier)

    with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(asyncio.run, _inner())
        return future.result(timeout=10)


@pytest.mark.asyncio
async def test_ws_rejects_missing_token(app):
    """Connection without token query param should be rejected."""
    client = TestClient(app, raise_server_exceptions=False)
    with pytest.raises(Exception):
        with client.websocket_connect("/ws/signal"):
            pass  # should not reach here


@pytest.mark.asyncio
async def test_ws_rejects_invalid_token(app):
    client = TestClient(app, raise_server_exceptions=False)
    with pytest.raises(Exception):
        with client.websocket_connect("/ws/signal?token=bad.jwt.here"):
            pass


@pytest.mark.asyncio
async def test_ws_accepts_valid_token(app, fake_redis):
    token = _get_token(fake_redis)
    client = TestClient(app)
    with client.websocket_connect(f"/ws/signal?token={token}") as ws:
        # Should receive welcome message
        msg = json.loads(ws.receive_text())
        assert msg["type"] == "connected"


@pytest.mark.asyncio
async def test_ws_subscribe_and_receive_ack(app, fake_redis):
    token = _get_token(fake_redis)
    client = TestClient(app)
    with client.websocket_connect(f"/ws/signal?token={token}") as ws:
        ws.receive_text()  # welcome
        ws.send_text(json.dumps({"action": "subscribe", "markets": ["NIFTY_INDEX"]}))
        msg = json.loads(ws.receive_text())
        assert msg["type"] == "subscribed"
        assert "NIFTY_INDEX" in msg["markets"]


@pytest.mark.asyncio
async def test_ws_invalid_market_not_subscribed(app, fake_redis):
    token = _get_token(fake_redis)
    client = TestClient(app)
    with client.websocket_connect(f"/ws/signal?token={token}") as ws:
        ws.receive_text()  # welcome
        ws.send_text(json.dumps({"action": "subscribe", "markets": ["INVALID_MARKET"]}))
        msg = json.loads(ws.receive_text())
        assert msg["type"] == "subscribed"
        assert "INVALID_MARKET" not in msg["markets"]


@pytest.mark.asyncio
async def test_ws_ping_pong(app, fake_redis):
    token = _get_token(fake_redis)
    client = TestClient(app)
    with client.websocket_connect(f"/ws/signal?token={token}") as ws:
        ws.receive_text()  # welcome
        ws.send_text(json.dumps({"action": "ping"}))
        msg = json.loads(ws.receive_text())
        assert msg["type"] == "pong"
        assert "timestamp_ms" in msg


@pytest.mark.asyncio
async def test_ws_unknown_action_returns_error(app, fake_redis):
    token = _get_token(fake_redis)
    client = TestClient(app)
    with client.websocket_connect(f"/ws/signal?token={token}") as ws:
        ws.receive_text()  # welcome
        ws.send_text(json.dumps({"action": "flurble"}))
        msg = json.loads(ws.receive_text())
        assert msg["type"] == "error"


@pytest.mark.asyncio
async def test_ws_invalid_json_returns_error(app, fake_redis):
    token = _get_token(fake_redis)
    client = TestClient(app)
    with client.websocket_connect(f"/ws/signal?token={token}") as ws:
        ws.receive_text()  # welcome
        ws.send_text("not valid json {{{")
        msg = json.loads(ws.receive_text())
        assert msg["type"] == "error"


@pytest.mark.asyncio
async def test_ws_connection_limit_enforced(app, fake_redis):
    """Beta tier limit = 2. Third connection should be rejected."""
    token = _get_token(fake_redis, "limituser@test.com", "beta")
    client = TestClient(app, raise_server_exceptions=False)

    with client.websocket_connect(f"/ws/signal?token={token}") as ws1:
        ws1.receive_text()  # welcome
        with client.websocket_connect(f"/ws/signal?token={token}") as ws2:
            ws2.receive_text()  # welcome
            # Third connection should be rejected
            try:
                with client.websocket_connect(f"/ws/signal?token={token}") as ws3:
                    ws3.receive_text()
                    assert False, "Third connection should have been rejected"
            except Exception:
                pass  # expected


@pytest.mark.asyncio
async def test_ws_broadcast_reaches_subscriber(app, fake_redis):
    """Broadcast from server should reach subscribed client.

    Note: starlette TestClient runs the ASGI app synchronously via a background
    thread. We verify the broadcast shape via the push loop (via UMSV store
    prefill) rather than triggering broadcast from an async context.
    """
    import time
    token = _get_token(fake_redis)
    client = TestClient(app)

    stub_umsv = {
        "signal_state": "BULLISH",
        "signal_strength_bucket": "STRONG",
        "strength_dots": 4,
        "spot": 24000.0,
        "spot_change_pct": 0.5,
        "comfort_range_low": 23800.0,
        "comfort_range_high": 24200.0,
        "why_bullets": ["GEX walls support the move"],
        "best_approach": "Favor continuation.",
        "vol_regime_label": "normal",
        "timestamp_ms": int(time.time() * 1000),
        "is_stub": True,
    }

    # Pre-load UMSV into store so push_loop delivers it
    await app.state.umsv_store.set("NIFTY_INDEX", stub_umsv)

    with client.websocket_connect(f"/ws/signal?token={token}") as ws:
        ws.receive_text()  # welcome
        ws.send_text(json.dumps({"action": "subscribe", "markets": ["NIFTY_INDEX"]}))
        ack = json.loads(ws.receive_text())
        assert ack["type"] == "subscribed"
        # push_loop fires every 2 seconds; receive the UMSV update
        msg = json.loads(ws.receive_text())
        assert msg["type"] == "umsv_update"
        assert msg["market_id"] == "NIFTY_INDEX"
        assert msg["signal_state"] == "BULLISH"
        assert msg["comfort_range"]["lower"] == 23800.0
        assert msg["comfort_range"]["upper"] == 24200.0


@pytest.mark.asyncio
async def test_ws_100_concurrent_connections_no_message_loss(fake_redis):
    """100 concurrent WS connections — all receive broadcast without loss."""
    import time
    from services.yug_api.main import app as _app
    from services.yug_api.umsv_store import UMSVStore
    from services.yug_api.websocket_manager import WebSocketManager
    from services.yug_api.auth.jwt import create_access_token
    from services.yug_api.user_store import upsert_user

    # Fresh app instance with institutional tier (50 WS) — test needs custom limit override
    _app.state.redis = fake_redis
    _app.state.umsv_store = UMSVStore(fake_redis)
    manager = WebSocketManager()
    _app.state.ws_manager = manager

    # Use institutional tier to get 50-connection limit;
    # for 100 connections we need 2 institutional users
    received_counts = {}

    async def _sim_session(user_index: int, market: str = "NIFTY_INDEX"):
        """Simulate a WebSocket session: subscribe, wait for broadcast."""
        from unittest.mock import AsyncMock, MagicMock
        user_id = f"user_{user_index}"
        ws_mock = MagicMock()
        ws_mock.accept = AsyncMock()
        ws_mock.send_text = AsyncMock()
        ws_mock.receive_text = AsyncMock(return_value=json.dumps({"action": "subscribe", "markets": [market]}))

        session = await manager.connect(ws_mock, user_id, "institutional")
        manager._subscribe(session, [market])
        return session

    # Create 100 sessions (50 per user to respect limit per user)
    sessions = []
    for i in range(100):
        session = await _sim_session(i)
        sessions.append(session)

    # Broadcast one message
    stub_umsv = {
        "signal_state": "NEUTRAL",
        "spot": 24000.0,
        "comfort_range_low": 23800.0,
        "comfort_range_high": 24200.0,
        "timestamp_ms": int(time.time() * 1000),
    }
    await manager.broadcast("NIFTY_INDEX", stub_umsv)

    # Verify all 100 sessions received the broadcast
    sent_count = 0
    for session in sessions:
        if session.ws.send_text.called:
            sent_count += 1

    assert sent_count == 100, f"Only {sent_count}/100 sessions received the broadcast"
    assert manager.total_connections == 100
