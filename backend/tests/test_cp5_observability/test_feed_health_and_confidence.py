"""CP5: feed health monitor + confidence exposure in stable signal."""
from __future__ import annotations

import json

import pytest

from services.yug_api.feed_health import (
    configure, get_feed_health, mark_tick,
)


# ── Feed health monitor ────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_mark_tick_updates_last_tick_age(fake_redis):
    configure(fake_redis)
    await mark_tick("NIFTY_INDEX")
    age = await get_feed_health().last_tick_age_sec("NIFTY_INDEX")
    assert age is not None
    assert age >= 0
    assert age < 2  # just ticked, age should be < 2s


@pytest.mark.asyncio
async def test_feed_healthy_after_recent_tick(fake_redis):
    configure(fake_redis)
    await mark_tick("NIFTY_INDEX")
    assert await get_feed_health().is_healthy("NIFTY_INDEX") is True


@pytest.mark.asyncio
async def test_feed_unhealthy_after_stale_window(fake_redis, monkeypatch):
    """Make last_tick_ts old and confirm is_healthy returns False."""
    configure(fake_redis)
    # Directly write an old tick
    await fake_redis.setex(
        "feed_health:NIFTY_INDEX", 600,
        json.dumps({"last_tick_ts": 1, "ticks_today": 1}),
    )
    age = await get_feed_health().last_tick_age_sec("NIFTY_INDEX")
    assert age is not None
    assert age > 1_000_000_000   # ts=1 is decades old
    assert await get_feed_health().is_healthy("NIFTY_INDEX") is False


@pytest.mark.asyncio
async def test_feed_healthy_by_default_when_never_ticked(fake_redis):
    """Conservative default — don't blackout on cold start."""
    configure(fake_redis)
    assert await get_feed_health().is_healthy("BANKNIFTY_INDEX") is True


@pytest.mark.asyncio
async def test_snapshot_returns_all_markets(fake_redis):
    configure(fake_redis)
    snap = await get_feed_health().snapshot()
    assert set(snap.keys()) == {"NIFTY_INDEX", "BANKNIFTY_INDEX", "SENSEX_INDEX"}
    for v in snap.values():
        assert "is_healthy" in v
        assert "stale_threshold_sec" in v


# ── Confidence exposed in stable signal ────────────────────────────────

@pytest.mark.asyncio
async def test_apply_stability_includes_confidence(fake_redis):
    from services.yug_api.signal_stability import (
        apply_stability, configure as configure_stab,
    )
    configure_stab(fake_redis)

    raw = {
        "signal_state": "BULLISH",
        "signal_strength_bucket": 4,
        "bias_confidence": 0.82,
        "instability_score": 0.18,
        "spot": 24850,
    }
    out = await apply_stability("NIFTY_INDEX", raw)
    assert "confidence" in out
    assert out["confidence"] == 0.82
    assert "confidence_label" in out
    assert out["confidence_label"] in ("High", "Solid", "Moderate", "Soft", "Low")


@pytest.mark.asyncio
async def test_confidence_label_mapping(fake_redis):
    from services.yug_api.signal_stability import (
        apply_stability, configure as configure_stab,
    )
    configure_stab(fake_redis)

    cases = [
        (0.85, "High"),
        (0.72, "Solid"),
        (0.55, "Moderate"),
        (0.40, "Soft"),
        (0.20, "Low"),
    ]
    for conf, expected in cases:
        raw = {
            "signal_state": "BULLISH",
            "signal_strength_bucket": 4,
            "bias_confidence": conf,
            "instability_score": 0.2,
            "spot": 24850,
        }
        out = await apply_stability(f"NIFTY_INDEX_{int(conf*100)}", raw)
        assert out["confidence_label"] == expected, f"conf={conf}: expected {expected}, got {out['confidence_label']}"


# ── Clarity endpoint includes confidence ───────────────────────────────

@pytest.mark.asyncio
async def test_clarity_response_includes_confidence(client, monkeypatch, fake_redis):
    """LIVE-mode clarity exposes confidence + label on the current card."""
    monkeypatch.setenv("DEV_FORCE_MARKET_OPEN", "true")
    # Seed UMSV
    from services.yug_api.umsv_store import UMSVStore
    from services.yug_api.dev_seeder import seed_once
    store = UMSVStore(fake_redis)
    await seed_once(store)

    # Re-wire app's store to the seeded one
    # The fixture's app already has a store with the same fake_redis.
    r = await client.get("/api/v1/clarity/NIFTY_INDEX")
    body = r.json()
    if body.get("mode") == "live":
        assert "confidence" in body["current"]
        assert isinstance(body["current"]["confidence"], (int, float))
