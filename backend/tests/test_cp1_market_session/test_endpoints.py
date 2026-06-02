"""CP1: HTTP endpoint behaviour with the new mode-aware envelopes."""
from __future__ import annotations

import pytest


@pytest.mark.asyncio
async def test_market_clock_endpoint_returns_state(client):
    """GET /api/v1/market/clock — public, returns full state dict."""
    r = await client.get("/api/v1/market/clock")
    assert r.status_code == 200
    body = r.json()
    for key in ("state", "state_label", "is_live_facing",
                "allows_writes", "is_trading_day",
                "next_open_label", "next_event_label"):
        assert key in body


@pytest.mark.asyncio
async def test_market_state_only_endpoint(client):
    r = await client.get("/api/v1/market/state-only")
    assert r.status_code == 200
    body = r.json()
    assert set(body.keys()) == {"state", "is_live_facing", "allows_writes"}


@pytest.mark.asyncio
async def test_clarity_returns_live_mode_when_market_open(client, monkeypatch):
    monkeypatch.setenv("DEV_FORCE_MARKET_OPEN", "true")
    r = await client.get("/api/v1/clarity/NIFTY_INDEX")
    assert r.status_code == 200
    body = r.json()
    assert body["mode"] == "live"
    assert "journey" in body
    assert "alternative" in body


@pytest.mark.asyncio
async def test_clarity_returns_closed_mode_on_weekend(client, monkeypatch):
    monkeypatch.setenv("MARKET_CLOCK_NOW", "2026-05-17T12:00:00+05:30")
    monkeypatch.delenv("DEV_FORCE_MARKET_OPEN", raising=False)

    r = await client.get("/api/v1/clarity/NIFTY_INDEX")
    assert r.status_code == 200
    body = r.json()
    assert body["mode"] == "closed"
    assert body["session_state"] == "WEEKEND"
    assert "journey" not in body         # never live data in closed mode
    assert "alternative" not in body
    assert "message" in body
    assert body["next_open_label"]       # tells user when it opens


@pytest.mark.asyncio
async def test_clarity_returns_closed_mode_on_holiday(client, monkeypatch):
    monkeypatch.setenv("MARKET_CLOCK_NOW", "2026-01-26T10:00:00+05:30")
    monkeypatch.delenv("DEV_FORCE_MARKET_OPEN", raising=False)

    r = await client.get("/api/v1/clarity/NIFTY_INDEX")
    body = r.json()
    assert body["mode"] == "closed"
    assert body["session_state"] == "HOLIDAY"


@pytest.mark.asyncio
async def test_clarity_returns_calibrating_envelope(client, monkeypatch):
    monkeypatch.setenv("MARKET_CLOCK_NOW", "2026-05-18T09:20:00+05:30")  # CAL
    monkeypatch.delenv("DEV_FORCE_MARKET_OPEN", raising=False)

    r = await client.get("/api/v1/clarity/NIFTY_INDEX")
    body = r.json()
    assert body["mode"] == "calibrating"
    assert body["session_state"] == "CALIBRATING"
    assert "journey" not in body


@pytest.mark.asyncio
async def test_planner_returns_active_during_live(client, monkeypatch):
    monkeypatch.setenv("DEV_FORCE_MARKET_OPEN", "true")

    r = await client.get("/api/v1/plan/NIFTY_INDEX")
    assert r.status_code == 200
    body = r.json()
    assert body["mode"] == "active"
    assert len(body["choices"]) == 4


@pytest.mark.asyncio
async def test_planner_offline_on_weekend(client, monkeypatch):
    monkeypatch.setenv("MARKET_CLOCK_NOW", "2026-05-17T12:00:00+05:30")
    monkeypatch.delenv("DEV_FORCE_MARKET_OPEN", raising=False)

    r = await client.get("/api/v1/plan/NIFTY_INDEX")
    body = r.json()
    assert body["mode"] in ("offline", "recap", "calibrating")
    assert "choices" not in body
    assert "message" in body


@pytest.mark.asyncio
async def test_planner_offline_after_close(client, monkeypatch):
    monkeypatch.setenv("MARKET_CLOCK_NOW", "2026-05-18T16:00:00+05:30")
    monkeypatch.delenv("DEV_FORCE_MARKET_OPEN", raising=False)

    r = await client.get("/api/v1/plan/NIFTY_INDEX")
    body = r.json()
    assert body["mode"] != "active"


@pytest.mark.asyncio
async def test_planner_calibrating_during_warmup(client, monkeypatch):
    monkeypatch.setenv("MARKET_CLOCK_NOW", "2026-05-18T09:20:00+05:30")
    monkeypatch.delenv("DEV_FORCE_MARKET_OPEN", raising=False)

    r = await client.get("/api/v1/plan/NIFTY_INDEX")
    body = r.json()
    assert body["mode"] == "calibrating"


# ── The integration question: does Yug stop talking after 3:30? ────────────

@pytest.mark.asyncio
async def test_clarity_at_3_31_pm_returns_frozen_not_live(client, monkeypatch, fake_redis):
    """At 15:31 IST, Clarity must NOT return a 'live' mode envelope."""
    # First, write a signal at 15:00 IST so there's something to freeze
    monkeypatch.setenv("MARKET_CLOCK_NOW", "2026-05-18T15:00:00+05:30")
    monkeypatch.delenv("DEV_FORCE_MARKET_OPEN", raising=False)
    raw_umsv = {
        "market_id": "NIFTY_INDEX",
        "signal_state": "BULLISH",
        "signal_strength_bucket": 4,
        "spot": 24850.0,
        "comfort_range_low": 24650, "comfort_range_high": 25050,
        "why_bullets": ["Test bullet"],
    }
    from services.yug_api.umsv_store import UMSVStore
    store = UMSVStore(fake_redis)
    # Re-wire app's store to the test redis
    await store.set("NIFTY_INDEX", raw_umsv)

    # Now flip clock to 15:31 — market closed
    monkeypatch.setenv("MARKET_CLOCK_NOW", "2026-05-18T15:31:00+05:30")
    r = await client.get("/api/v1/clarity/NIFTY_INDEX")
    body = r.json()
    assert body["mode"] != "live"
    assert body["mode"] == "frozen"
    assert body["today_final"]["signal_state"] == "BULLISH"
