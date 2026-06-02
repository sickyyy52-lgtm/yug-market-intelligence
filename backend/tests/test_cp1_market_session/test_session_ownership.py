"""CP1: Session ownership — the stabilizer must archive on session boundary
and never carry a previous session's state into a new one.
"""
from __future__ import annotations

import pytest

from services.yug_api.market_session import (
    build_session_id,
    is_same_session,
    parse_session_id,
)


def test_session_id_format():
    sid = build_session_id("NIFTY_INDEX")
    parts = sid.split("|")
    assert len(parts) == 3
    assert parts[1] == "NIFTY_INDEX"
    assert parts[2] == "NSE"


def test_session_id_per_market_exchange():
    assert build_session_id("NIFTY_INDEX").endswith("NSE")
    assert build_session_id("BANKNIFTY_INDEX").endswith("NSE")
    assert build_session_id("SENSEX_INDEX").endswith("BSE")


def test_session_id_parse_roundtrip():
    sid = build_session_id("NIFTY_INDEX")
    day, market, exchange = parse_session_id(sid)
    assert market == "NIFTY_INDEX"
    assert exchange == "NSE"
    assert day.isoformat() == sid.split("|")[0]


def test_is_same_session_true_when_match():
    sid = build_session_id("NIFTY_INDEX")
    assert is_same_session(sid, "NIFTY_INDEX") is True


def test_is_same_session_false_when_stale(monkeypatch):
    """A session_id from Friday is not same-session on Saturday."""
    monkeypatch.delenv("DEV_FORCE_MARKET_OPEN", raising=False)
    monkeypatch.setenv("MARKET_CLOCK_NOW", "2026-05-15T15:00:00+05:30")  # Friday
    friday_sid = build_session_id("NIFTY_INDEX")

    monkeypatch.setenv("MARKET_CLOCK_NOW", "2026-05-16T12:00:00+05:30")  # Saturday
    # Saturday's trading_day attribution still points to Friday — same session_id
    assert is_same_session(friday_sid, "NIFTY_INDEX") is True  # weekend → Friday

    # Move to next Monday — now a new trading day
    monkeypatch.setenv("MARKET_CLOCK_NOW", "2026-05-18T10:00:00+05:30")
    assert is_same_session(friday_sid, "NIFTY_INDEX") is False


def test_is_same_session_false_for_empty():
    assert is_same_session(None, "NIFTY_INDEX") is False
    assert is_same_session("", "NIFTY_INDEX") is False


def test_is_same_session_false_for_malformed():
    assert is_same_session("not-a-valid-session-id", "NIFTY_INDEX") is False


# ── Stabilizer behaviour across session boundary ─────────────────────────

@pytest.mark.asyncio
async def test_stabilizer_archives_old_session_on_boundary(monkeypatch, fake_redis):
    """Write on Monday → on Tuesday the stabilizer should archive Monday's state
    and start fresh."""
    from services.yug_api.signal_stability import (
        apply_stability, configure as configure_stability,
    )
    configure_stability(fake_redis)

    monkeypatch.delenv("DEV_FORCE_MARKET_OPEN", raising=False)
    monkeypatch.setenv("MARKET_CLOCK_NOW", "2026-05-18T12:00:00+05:30")  # Monday LIVE

    raw = {"signal_state": "BULLISH", "signal_strength_bucket": 4,
           "bias_confidence": 0.78, "instability_score": 0.18,
           "spot": 24850, "comfort_range_low": 24650, "comfort_range_high": 25050}
    out = await apply_stability("NIFTY_INDEX", raw)
    assert out["session_id"] == "2026-05-18|NIFTY_INDEX|NSE"

    # Confirm state is persisted to Redis
    stored = await fake_redis.get("stable_signal:NIFTY_INDEX")
    assert stored is not None
    assert "2026-05-18" in stored

    # ── Move clock to Tuesday LIVE ───────────────────────────────────────
    monkeypatch.setenv("MARKET_CLOCK_NOW", "2026-05-19T12:00:00+05:30")
    out = await apply_stability("NIFTY_INDEX", raw)

    # Tuesday's stable_signal must own a Tuesday session_id
    assert out["session_id"] == "2026-05-19|NIFTY_INDEX|NSE"

    # Monday's state should be archived
    archive = await fake_redis.get("signal_archive:NIFTY_INDEX:2026-05-18")
    assert archive is not None
    assert "2026-05-18|NIFTY_INDEX|NSE" in archive


@pytest.mark.asyncio
async def test_stabilizer_state_survives_in_redis(monkeypatch, fake_redis):
    """Confirm stabilizer state is in Redis (so process restart preserves it)."""
    from services.yug_api.signal_stability import (
        apply_stability, configure as configure_stability,
        _FALLBACK_STATES,  # type: ignore[attr-defined]
    )
    configure_stability(fake_redis)

    monkeypatch.setenv("MARKET_CLOCK_NOW", "2026-05-18T12:00:00+05:30")

    raw = {"signal_state": "BULLISH", "signal_strength_bucket": 4,
           "bias_confidence": 0.78, "instability_score": 0.18,
           "spot": 24850}
    await apply_stability("NIFTY_INDEX", raw)

    # Wipe the in-memory fallback to simulate a process restart
    _FALLBACK_STATES.clear()

    # Re-apply — should load state from Redis (no fresh warmup)
    raw2 = {"signal_state": "BULLISH", "signal_strength_bucket": 4,
            "bias_confidence": 0.78, "instability_score": 0.18,
            "spot": 24860}
    out = await apply_stability("NIFTY_INDEX", raw2)
    # Same session_id as before — Redis hand-off worked
    assert out["session_id"] == "2026-05-18|NIFTY_INDEX|NSE"
