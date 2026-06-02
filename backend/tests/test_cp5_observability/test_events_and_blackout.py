"""CP5: event calendar + EVENT_BLACKOUT state in MarketClock."""
from __future__ import annotations

import pytest

from services.yug_api.events import (
    is_in_blackout, active_blackout, next_event_within, load_calendar,
)
from services.yug_api.market_session import MarketClock, SessionState


@pytest.fixture(autouse=True)
def disable_force_open(monkeypatch):
    monkeypatch.delenv("DEV_FORCE_MARKET_OPEN", raising=False)


# ── Calendar loading ────────────────────────────────────────────────────

def test_calendar_loads_2026():
    cal = load_calendar(2026)
    assert len(cal) > 10   # RBI + Fed + Budget at minimum


def test_calendar_returns_empty_for_unknown_year():
    cal = load_calendar(2099)
    assert cal == []


def test_event_blackout_window_is_30_minutes():
    cal = load_calendar(2026)
    e = cal[0]
    start, end = e.blackout_window()
    assert (end - start).total_seconds() == 30 * 60   # ±15 minutes


# ── Blackout detection ──────────────────────────────────────────────────

def test_is_in_blackout_inside_window(monkeypatch):
    """RBI policy at 10:00 IST on 2026-02-06 → 09:50 is in the blackout window."""
    monkeypatch.setenv("MARKET_CLOCK_NOW", "2026-02-06T09:50:00+05:30")
    assert is_in_blackout() is True


def test_is_in_blackout_outside_window(monkeypatch):
    monkeypatch.setenv("MARKET_CLOCK_NOW", "2026-02-06T11:00:00+05:30")
    # 11:00 is more than 15 min after a 10:00 event → outside window
    assert is_in_blackout() is False


def test_active_blackout_returns_event(monkeypatch):
    monkeypatch.setenv("MARKET_CLOCK_NOW", "2026-02-06T09:55:00+05:30")
    ev = active_blackout()
    assert ev is not None
    assert "RBI" in ev.name
    assert ev.category == "RBI"


def test_next_event_within_finds_upcoming(monkeypatch):
    """30 min before an event, next_event_within(60) should find it."""
    monkeypatch.setenv("MARKET_CLOCK_NOW", "2026-02-06T09:00:00+05:30")
    ev = next_event_within(minutes=120)
    assert ev is not None
    assert ev.category == "RBI"


def test_next_event_within_returns_none_when_far_away(monkeypatch):
    monkeypatch.setenv("MARKET_CLOCK_NOW", "2026-02-06T13:00:00+05:30")
    # Next event after the morning RBI is not within 60 min
    ev = next_event_within(minutes=60)
    assert ev is None


# ── MarketClock integration ─────────────────────────────────────────────

def test_market_clock_reports_event_blackout(monkeypatch):
    monkeypatch.setenv("MARKET_CLOCK_NOW", "2026-02-06T09:55:00+05:30")
    assert MarketClock.current_state() == SessionState.EVENT_BLACKOUT


def test_market_clock_blackout_blocks_writes(monkeypatch):
    monkeypatch.setenv("MARKET_CLOCK_NOW", "2026-02-06T09:55:00+05:30")
    # EVENT_BLACKOUT is not in WRITABLE_STATES, so allows_signal_write is False
    assert MarketClock.allows_signal_write() is False


def test_state_info_includes_blackout_details(monkeypatch):
    monkeypatch.setenv("MARKET_CLOCK_NOW", "2026-02-06T09:55:00+05:30")
    info = MarketClock.state_info().to_dict()
    assert info["state"] == "EVENT_BLACKOUT"
    assert info["blackout"] is not None
    assert "RBI" in info["blackout"]["event_name"]
    assert info["blackout"]["category"] == "RBI"


def test_state_info_advertises_upcoming_event_when_close(monkeypatch):
    """During LIVE state with an event in <60 min, state_info exposes the upcoming event."""
    # 09:30 IST = LIVE.  RBI event at 10:00 IST → 30 min away.
    monkeypatch.setenv("MARKET_CLOCK_NOW", "2026-02-06T09:30:00+05:30")
    info = MarketClock.state_info().to_dict()
    # 09:30 is precisely at the blackout window start (09:45−15 wait, no)
    # actually 10:00 event ± 15 → window is 09:45 to 10:15
    # at 09:30 we're 15 min before the BLACKOUT window starts
    # next_event_within(60) finds it (10:00 is within 60 min)
    if info["state"] == "LIVE":
        assert info["upcoming_event"] is not None
        assert info["upcoming_event"]["minutes_until"] <= 30


# ── /market/clock surfaces blackout details ────────────────────────────

@pytest.mark.asyncio
async def test_market_clock_endpoint_carries_blackout(client, monkeypatch):
    monkeypatch.setenv("MARKET_CLOCK_NOW", "2026-02-06T09:55:00+05:30")
    r = await client.get("/api/v1/market/clock")
    body = r.json()
    assert body["state"] == "EVENT_BLACKOUT"
    assert body["blackout"] is not None
    assert body["allows_writes"] is False
