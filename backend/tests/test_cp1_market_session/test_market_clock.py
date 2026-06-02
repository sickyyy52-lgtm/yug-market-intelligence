"""CP1: MarketClock state resolution at every boundary.

Uses MARKET_CLOCK_NOW to freeze time to specific moments and asserts the
state machine resolves correctly.  These are pure-Python tests — no Redis,
no HTTP.
"""
from __future__ import annotations

import pytest

from services.yug_api.market_session import MarketClock, SessionState


@pytest.fixture(autouse=True)
def disable_force_open(monkeypatch):
    """For this module, we want the real clock — not the forced-LIVE override."""
    monkeypatch.delenv("DEV_FORCE_MARKET_OPEN", raising=False)


def _freeze(monkeypatch, iso: str):
    monkeypatch.setenv("MARKET_CLOCK_NOW", iso)


# ── Weekday boundary tests ─────────────────────────────────────────────────

def test_off_hours_early_morning(monkeypatch):
    _freeze(monkeypatch, "2026-05-18T07:30:00+05:30")   # Monday 7:30 AM
    assert MarketClock.current_state() == SessionState.OFF_HOURS


def test_pre_open_at_eight(monkeypatch):
    _freeze(monkeypatch, "2026-05-18T08:00:00+05:30")
    assert MarketClock.current_state() == SessionState.PRE_OPEN


def test_pre_open_at_nine_fourteen(monkeypatch):
    _freeze(monkeypatch, "2026-05-18T09:14:59+05:30")
    assert MarketClock.current_state() == SessionState.PRE_OPEN


def test_calibrating_at_nine_fifteen(monkeypatch):
    _freeze(monkeypatch, "2026-05-18T09:15:00+05:30")
    assert MarketClock.current_state() == SessionState.CALIBRATING


def test_calibrating_at_nine_twentynine(monkeypatch):
    _freeze(monkeypatch, "2026-05-18T09:29:59+05:30")
    assert MarketClock.current_state() == SessionState.CALIBRATING


def test_live_at_nine_thirty(monkeypatch):
    _freeze(monkeypatch, "2026-05-18T09:30:00+05:30")
    assert MarketClock.current_state() == SessionState.LIVE


def test_live_at_noon(monkeypatch):
    _freeze(monkeypatch, "2026-05-18T12:00:00+05:30")
    assert MarketClock.current_state() == SessionState.LIVE


def test_closing_hour_at_three(monkeypatch):
    _freeze(monkeypatch, "2026-05-18T15:00:00+05:30")
    assert MarketClock.current_state() == SessionState.CLOSING_HOUR


def test_post_close_at_three_thirty(monkeypatch):
    _freeze(monkeypatch, "2026-05-18T15:30:00+05:30")
    assert MarketClock.current_state() == SessionState.POST_CLOSE


def test_evening_digest_at_five(monkeypatch):
    _freeze(monkeypatch, "2026-05-18T17:00:00+05:30")
    assert MarketClock.current_state() == SessionState.EVENING_DIGEST


def test_off_hours_late_evening(monkeypatch):
    _freeze(monkeypatch, "2026-05-18T23:30:00+05:30")
    assert MarketClock.current_state() == SessionState.OFF_HOURS


# ── Weekend ─────────────────────────────────────────────────────────────────

def test_saturday_morning(monkeypatch):
    _freeze(monkeypatch, "2026-05-16T10:00:00+05:30")   # Saturday
    assert MarketClock.current_state() == SessionState.WEEKEND


def test_sunday_afternoon(monkeypatch):
    _freeze(monkeypatch, "2026-05-17T14:00:00+05:30")   # Sunday
    assert MarketClock.current_state() == SessionState.WEEKEND


def test_sunday_during_market_hours_still_weekend(monkeypatch):
    """Even at 12:00 IST on a Sunday — WEEKEND, not LIVE."""
    _freeze(monkeypatch, "2026-05-17T12:00:00+05:30")
    assert MarketClock.current_state() == SessionState.WEEKEND


# ── Holidays ────────────────────────────────────────────────────────────────

def test_republic_day_is_holiday(monkeypatch):
    _freeze(monkeypatch, "2026-01-26T10:00:00+05:30")
    assert MarketClock.current_state() == SessionState.HOLIDAY


def test_christmas_is_holiday(monkeypatch):
    _freeze(monkeypatch, "2026-12-25T10:00:00+05:30")
    assert MarketClock.current_state() == SessionState.HOLIDAY


def test_holiday_name_populated(monkeypatch):
    _freeze(monkeypatch, "2026-01-26T10:00:00+05:30")
    info = MarketClock.state_info()
    assert info.state == SessionState.HOLIDAY
    assert info.holiday_name == "Republic Day"


# ── Predicates ──────────────────────────────────────────────────────────────

def test_allows_signal_write_only_during_writable_states(monkeypatch):
    # Writable states
    for iso in (
        "2026-05-18T09:15:00+05:30",   # CALIBRATING
        "2026-05-18T12:00:00+05:30",   # LIVE
        "2026-05-18T15:00:00+05:30",   # CLOSING_HOUR
    ):
        _freeze(monkeypatch, iso)
        assert MarketClock.allows_signal_write(), f"should allow at {iso}"

    # Non-writable states
    for iso in (
        "2026-05-18T15:30:00+05:30",   # POST_CLOSE
        "2026-05-18T08:30:00+05:30",   # PRE_OPEN
        "2026-05-17T12:00:00+05:30",   # WEEKEND
        "2026-01-26T12:00:00+05:30",   # HOLIDAY
    ):
        _freeze(monkeypatch, iso)
        assert not MarketClock.allows_signal_write(), f"should block at {iso}"


def test_force_open_overrides(monkeypatch):
    """DEV_FORCE_MARKET_OPEN should make the clock report LIVE regardless."""
    _freeze(monkeypatch, "2026-05-17T12:00:00+05:30")   # Sunday noon
    assert MarketClock.current_state() == SessionState.WEEKEND
    monkeypatch.setenv("DEV_FORCE_MARKET_OPEN", "true")
    assert MarketClock.current_state() == SessionState.LIVE
    assert MarketClock.allows_signal_write()


# ── Trading day attribution ────────────────────────────────────────────────

def test_trading_day_on_weekday_is_today(monkeypatch):
    _freeze(monkeypatch, "2026-05-18T12:00:00+05:30")
    assert MarketClock.trading_day().isoformat() == "2026-05-18"


def test_trading_day_on_saturday_is_friday(monkeypatch):
    _freeze(monkeypatch, "2026-05-16T12:00:00+05:30")   # Saturday
    assert MarketClock.trading_day().isoformat() == "2026-05-15"   # Friday


def test_trading_day_on_sunday_is_friday(monkeypatch):
    _freeze(monkeypatch, "2026-05-17T12:00:00+05:30")   # Sunday
    assert MarketClock.trading_day().isoformat() == "2026-05-15"


def test_trading_day_on_holiday_is_previous_trading_day(monkeypatch):
    _freeze(monkeypatch, "2026-01-26T12:00:00+05:30")   # Republic Day (Monday)
    # Previous trading day = Friday 2026-01-23
    assert MarketClock.trading_day().isoformat() == "2026-01-23"


# ── Next-open computation ──────────────────────────────────────────────────

def test_next_open_on_saturday_is_monday(monkeypatch):
    _freeze(monkeypatch, "2026-05-16T12:00:00+05:30")
    nxt = MarketClock.next_open_ist()
    assert nxt.isoformat() == "2026-05-18T09:15:00+05:30"


def test_next_open_after_close_is_tomorrow(monkeypatch):
    _freeze(monkeypatch, "2026-05-18T16:00:00+05:30")   # Monday post-close
    nxt = MarketClock.next_open_ist()
    assert nxt.isoformat() == "2026-05-19T09:15:00+05:30"


def test_next_open_skips_holiday(monkeypatch):
    # Sunday 2026-01-25 → next trading day is Tuesday 2026-01-27
    # (because Monday 2026-01-26 is Republic Day)
    _freeze(monkeypatch, "2026-01-25T12:00:00+05:30")
    nxt = MarketClock.next_open_ist()
    assert nxt.date().isoformat() == "2026-01-27"


# ── state_info() dict shape ────────────────────────────────────────────────

def test_state_info_dict_has_all_required_fields(monkeypatch):
    _freeze(monkeypatch, "2026-05-17T12:00:00+05:30")
    d = MarketClock.state_info().to_dict()
    required = {"now_ist", "state", "state_label", "is_live_facing",
                "allows_writes", "is_trading_day", "trading_day",
                "next_open_ist", "next_open_label", "next_event_label",
                "last_close_ist", "holiday_name"}
    assert required.issubset(d.keys())
    assert d["state"] == "WEEKEND"
    assert d["is_live_facing"] is False
    assert d["allows_writes"] is False
