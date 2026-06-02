"""CP09 — PushSender unit tests (pywebpush mocked)."""
from __future__ import annotations

import json
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from services.yug_api.push_sender import (
    PUBLIC_KEY_B64,
    broadcast_push,
    daily_brief_payload,
    send_push,
    signal_change_payload,
)


def _sub(endpoint: str = "https://push.example.com/abc") -> dict:
    return {"endpoint": endpoint, "keys": {"p256dh": "AAABBB", "auth": "CCCDDD"}}


# ── VAPID public key ──────────────────────────────────────────────────────────

def test_public_key_b64_is_nonempty():
    assert isinstance(PUBLIC_KEY_B64, str)
    assert len(PUBLIC_KEY_B64) >= 65     # P-256 uncompressed point in base64url


# ── Payload builders ──────────────────────────────────────────────────────────

def test_signal_change_payload_shape():
    p = signal_change_payload("NIFTY_INDEX", "BULLISH", "NEUTRAL")
    assert p["type"] == "signal_change"
    assert p["market_id"] == "NIFTY_INDEX"
    assert "NIFTY" in p["title"]
    assert "Bullish" in p["body"]
    assert "Neutral" in p["body"]
    assert p["url"] == "/clarity"


def test_daily_brief_payload_shape():
    p = daily_brief_payload()
    assert p["type"] == "daily_brief"
    assert p["url"] == "/brief"
    assert "Brief" in p["title"] or "Morning" in p["title"]


# ── send_push ─────────────────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_send_push_success():
    mock_response = MagicMock()
    mock_response.status_code = 201

    with patch("services.yug_api.push_sender.webpush", return_value=mock_response):
        result = await send_push(_sub(), {"title": "Test", "body": "Hello"})
    assert result is True


@pytest.mark.asyncio
async def test_send_push_410_returns_false():
    from pywebpush import WebPushException
    exc = WebPushException("Gone")
    mock_resp = MagicMock()
    mock_resp.status_code = 410
    exc.response = mock_resp

    with patch("services.yug_api.push_sender.webpush", side_effect=exc):
        result = await send_push(_sub(), {"title": "Test"})
    assert result is False


@pytest.mark.asyncio
async def test_send_push_network_error_returns_false():
    with patch("services.yug_api.push_sender.webpush", side_effect=Exception("timeout")):
        result = await send_push(_sub(), {"title": "Test"})
    assert result is False


# ── broadcast_push ────────────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_broadcast_push_counts():
    mock_resp = MagicMock()
    mock_resp.status_code = 201

    subs = [_sub(f"https://push.example.com/{i}") for i in range(5)]
    with patch("services.yug_api.push_sender.webpush", return_value=mock_resp):
        sent, failed = await broadcast_push(subs, {"title": "T", "body": "B"})
    assert sent == 5
    assert failed == 0


@pytest.mark.asyncio
async def test_broadcast_push_empty_list():
    sent, failed = await broadcast_push([], {"title": "T"})
    assert sent == 0
    assert failed == 0


@pytest.mark.asyncio
async def test_broadcast_push_partial_failure():
    call_count = 0

    def _webpush_sometimes_fails(*args, **kwargs):
        nonlocal call_count
        call_count += 1
        if call_count % 2 == 0:
            raise Exception("network error")
        return MagicMock(status_code=201)

    subs = [_sub(f"https://push.example.com/{i}") for i in range(4)]
    with patch("services.yug_api.push_sender.webpush", side_effect=_webpush_sometimes_fails):
        sent, failed = await broadcast_push(subs, {"title": "T"})
    assert sent == 2
    assert failed == 2
