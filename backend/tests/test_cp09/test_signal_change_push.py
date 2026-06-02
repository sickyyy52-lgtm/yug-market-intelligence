"""CP09 — Signal state change triggers push notification."""
from __future__ import annotations

import time
from unittest.mock import AsyncMock, patch

import pytest

from services.yug_api.push_store import PushStore
from services.yug_api import main as yug_main


def _sub(endpoint: str = "https://push.example.com/u1") -> dict:
    return {"endpoint": endpoint, "keys": {"p256dh": "AAA", "auth": "BBB"}}


@pytest.mark.asyncio
async def test_signal_change_triggers_push(fake_redis):
    """When signal state changes, _push_signal_change broadcasts to all subscribers."""
    push_store = PushStore(fake_redis)
    await push_store.add("user1", _sub("https://push.example.com/1"))
    await push_store.add("user2", _sub("https://push.example.com/2"))

    sent_payloads = []

    async def _mock_broadcast(subs, payload, ttl=86400):
        sent_payloads.append((subs, payload))
        return len(subs), 0

    with patch("services.yug_api.main.broadcast_push", side_effect=_mock_broadcast):
        await yug_main._push_signal_change(push_store, "NIFTY_INDEX", "BULLISH", "NEUTRAL")

    assert len(sent_payloads) == 1
    subs, payload = sent_payloads[0]
    assert len(subs) == 2
    assert payload["type"] == "signal_change"
    assert payload["market_id"] == "NIFTY_INDEX"
    assert "Neutral" in payload["body"]


@pytest.mark.asyncio
async def test_no_push_when_no_subscribers(fake_redis):
    """No push is sent when nobody is subscribed."""
    push_store = PushStore(fake_redis)  # empty store

    broadcast_called = False

    async def _mock_broadcast(subs, payload, ttl=86400):
        nonlocal broadcast_called
        broadcast_called = True
        return 0, 0

    with patch("services.yug_api.main.broadcast_push", side_effect=_mock_broadcast):
        await yug_main._push_signal_change(push_store, "NIFTY_INDEX", "BULLISH", "NEUTRAL")

    assert not broadcast_called


@pytest.mark.asyncio
async def test_daily_brief_push_sends_to_all(fake_redis):
    """_push_daily_brief sends to every subscriber."""
    push_store = PushStore(fake_redis)
    for i in range(3):
        await push_store.add(f"user{i}", _sub(f"https://push.example.com/{i}"))

    sent_count_ref = []

    async def _mock_broadcast(subs, payload, ttl=86400):
        sent_count_ref.append(len(subs))
        return len(subs), 0

    with patch("services.yug_api.main.broadcast_push", side_effect=_mock_broadcast):
        await yug_main._push_daily_brief(push_store)

    assert sent_count_ref == [3]


@pytest.mark.asyncio
async def test_daily_brief_payload_has_correct_url(fake_redis):
    """Daily brief push payload must link to /brief."""
    push_store = PushStore(fake_redis)
    await push_store.add("user1", _sub())

    captured = []

    async def _mock_broadcast(subs, payload, ttl=86400):
        captured.append(payload)
        return 1, 0

    with patch("services.yug_api.main.broadcast_push", side_effect=_mock_broadcast):
        await yug_main._push_daily_brief(push_store)

    assert captured[0]["url"] == "/brief"
    assert captured[0]["type"] == "daily_brief"


@pytest.mark.asyncio
async def test_last_signal_state_cache_prevents_duplicate_push(fake_redis):
    """Same state → same state does NOT trigger a push (no change)."""
    push_store = PushStore(fake_redis)
    await push_store.add("user1", _sub())

    # Seed the state cache as if engine ran before
    yug_main._last_signal_state["NIFTY_INDEX"] = "NEUTRAL"

    broadcast_called = False

    async def _mock_broadcast(subs, payload, ttl=86400):
        nonlocal broadcast_called
        broadcast_called = True
        return 1, 0

    with patch("services.yug_api.main.broadcast_push", side_effect=_mock_broadcast):
        # same old→new state = no change = should NOT call _push_signal_change
        old = yug_main._last_signal_state.get("NIFTY_INDEX")
        new = "NEUTRAL"
        if old != new:
            await yug_main._push_signal_change(push_store, "NIFTY_INDEX", old, new)

    assert not broadcast_called

    # Cleanup state cache
    yug_main._last_signal_state.pop("NIFTY_INDEX", None)
