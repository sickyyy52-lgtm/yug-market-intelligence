"""CP1: UMSVStore write guard tests.

Confirms the store rejects writes when the market is closed — the single
most important behaviour change in CP1.  This is the rule that prevents
Yug from generating signals on weekends.
"""
from __future__ import annotations

import pytest


_RAW_UMSV = {
    "market_id": "NIFTY_INDEX",
    "signal_state": "BULLISH",
    "signal_strength_bucket": 4,
    "spot": 24850.0,
    "comfort_range_low": 24650,
    "comfort_range_high": 25050,
}


@pytest.mark.asyncio
async def test_writes_succeed_during_live(monkeypatch, fake_redis):
    """LIVE state → writes accepted."""
    monkeypatch.setenv("MARKET_CLOCK_NOW", "2026-05-18T12:00:00+05:30")
    monkeypatch.delenv("DEV_FORCE_MARKET_OPEN", raising=False)

    from services.yug_api.umsv_store import UMSVStore
    store = UMSVStore(fake_redis)
    assert await store.set("NIFTY_INDEX", _RAW_UMSV) is True

    stored = await store.get("NIFTY_INDEX")
    assert stored is not None
    assert stored["signal_state"] == "BULLISH"


@pytest.mark.asyncio
async def test_writes_rejected_on_saturday(monkeypatch, fake_redis):
    monkeypatch.setenv("MARKET_CLOCK_NOW", "2026-05-16T12:00:00+05:30")  # Sat
    monkeypatch.delenv("DEV_FORCE_MARKET_OPEN", raising=False)

    from services.yug_api.umsv_store import UMSVStore
    store = UMSVStore(fake_redis)
    assert await store.set("NIFTY_INDEX", _RAW_UMSV) is False


@pytest.mark.asyncio
async def test_writes_rejected_on_sunday(monkeypatch, fake_redis):
    monkeypatch.setenv("MARKET_CLOCK_NOW", "2026-05-17T12:00:00+05:30")
    monkeypatch.delenv("DEV_FORCE_MARKET_OPEN", raising=False)

    from services.yug_api.umsv_store import UMSVStore
    store = UMSVStore(fake_redis)
    assert await store.set("NIFTY_INDEX", _RAW_UMSV) is False


@pytest.mark.asyncio
async def test_writes_rejected_after_close(monkeypatch, fake_redis):
    """At 15:30:01 IST on a weekday, writes are blocked."""
    monkeypatch.setenv("MARKET_CLOCK_NOW", "2026-05-18T15:30:01+05:30")
    monkeypatch.delenv("DEV_FORCE_MARKET_OPEN", raising=False)

    from services.yug_api.umsv_store import UMSVStore
    store = UMSVStore(fake_redis)
    assert await store.set("NIFTY_INDEX", _RAW_UMSV) is False


@pytest.mark.asyncio
async def test_writes_rejected_pre_open(monkeypatch, fake_redis):
    """At 8:30 IST — pre-open auction, no writes yet."""
    monkeypatch.setenv("MARKET_CLOCK_NOW", "2026-05-18T08:30:00+05:30")
    monkeypatch.delenv("DEV_FORCE_MARKET_OPEN", raising=False)

    from services.yug_api.umsv_store import UMSVStore
    store = UMSVStore(fake_redis)
    assert await store.set("NIFTY_INDEX", _RAW_UMSV) is False


@pytest.mark.asyncio
async def test_writes_rejected_on_holiday(monkeypatch, fake_redis):
    monkeypatch.setenv("MARKET_CLOCK_NOW", "2026-01-26T12:00:00+05:30")
    monkeypatch.delenv("DEV_FORCE_MARKET_OPEN", raising=False)

    from services.yug_api.umsv_store import UMSVStore
    store = UMSVStore(fake_redis)
    assert await store.set("NIFTY_INDEX", _RAW_UMSV) is False


@pytest.mark.asyncio
async def test_set_force_bypasses_guard(monkeypatch, fake_redis):
    """set_force() is the escape hatch for Historian + tests."""
    monkeypatch.setenv("MARKET_CLOCK_NOW", "2026-05-17T12:00:00+05:30")
    monkeypatch.delenv("DEV_FORCE_MARKET_OPEN", raising=False)

    from services.yug_api.umsv_store import UMSVStore
    store = UMSVStore(fake_redis)
    assert await store.set_force("NIFTY_INDEX", _RAW_UMSV) is True


@pytest.mark.asyncio
async def test_force_open_env_var_lifts_guard(monkeypatch, fake_redis):
    """DEV_FORCE_MARKET_OPEN=true should let writes through on a Sunday."""
    monkeypatch.setenv("MARKET_CLOCK_NOW", "2026-05-17T12:00:00+05:30")
    monkeypatch.setenv("DEV_FORCE_MARKET_OPEN", "true")

    from services.yug_api.umsv_store import UMSVStore
    store = UMSVStore(fake_redis)
    assert await store.set("NIFTY_INDEX", _RAW_UMSV) is True


@pytest.mark.asyncio
async def test_session_id_is_stamped_on_write(monkeypatch, fake_redis):
    monkeypatch.setenv("MARKET_CLOCK_NOW", "2026-05-18T12:00:00+05:30")
    monkeypatch.delenv("DEV_FORCE_MARKET_OPEN", raising=False)

    from services.yug_api.umsv_store import UMSVStore
    store = UMSVStore(fake_redis)
    await store.set("NIFTY_INDEX", _RAW_UMSV)

    stored = await store.get("NIFTY_INDEX")
    assert stored["session_id"] == "2026-05-18|NIFTY_INDEX|NSE"
    assert "captured_at" in stored


@pytest.mark.asyncio
async def test_get_returns_none_when_market_closed_and_no_data(monkeypatch, fake_redis):
    """When nothing is stored AND market is closed → return None, NOT a stub.

    Disable the test-level ALLOW_STUB_FALLBACK so this asserts the actual
    production policy (no fake data, ever).
    """
    monkeypatch.setenv("MARKET_CLOCK_NOW", "2026-05-17T12:00:00+05:30")  # Sunday
    monkeypatch.delenv("DEV_FORCE_MARKET_OPEN", raising=False)
    monkeypatch.setenv("ALLOW_STUB_FALLBACK", "false")

    from services.yug_api.umsv_store import UMSVStore
    store = UMSVStore(fake_redis)
    assert await store.get("NIFTY_INDEX") is None


@pytest.mark.asyncio
async def test_frozen_signal_survives_into_weekend(monkeypatch, fake_redis):
    """Write Friday 15:00 → read Saturday → same signal returned (frozen)."""
    from services.yug_api.umsv_store import UMSVStore
    store = UMSVStore(fake_redis)

    # Friday 15:00 IST — CLOSING_HOUR, writes allowed
    monkeypatch.setenv("MARKET_CLOCK_NOW", "2026-05-15T15:00:00+05:30")
    monkeypatch.delenv("DEV_FORCE_MARKET_OPEN", raising=False)
    assert await store.set("NIFTY_INDEX", _RAW_UMSV) is True

    # Manually extend TTL (mirrors the 15:30 cron freeze hook)
    await store.freeze_current("NIFTY_INDEX")

    # Saturday 14:00 IST — no writes allowed, but read should still work
    monkeypatch.setenv("MARKET_CLOCK_NOW", "2026-05-16T14:00:00+05:30")
    stored = await store.get("NIFTY_INDEX")
    assert stored is not None
    assert stored["signal_state"] == "BULLISH"
    assert stored.get("is_frozen") is True
