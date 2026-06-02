"""CP3: DayRecord / WeekRecord persistence + round-trip tests."""
from __future__ import annotations

import json
from dataclasses import asdict
from datetime import date

import pytest

from services.yug_api.historian import (
    DayRecord, Historian, MarketDaySummary, MarketWeekSummary, WeekRecord,
)


def _sample_day_summary(market_id="NIFTY_INDEX") -> MarketDaySummary:
    return MarketDaySummary(
        market_id=market_id,
        display_name="Nifty 50" if market_id == "NIFTY_INDEX" else market_id,
        open_price=24800.0,
        high_price=24950.0,
        low_price=24750.0,
        close_price=24890.0,
        change_pct=0.36,
        final_signal_state="BULLISH",
        transitions=[{"from": "NEUTRAL", "to": "BULLISH", "ts": 1000, "persisted_sec": 600.0}],
        states_held={"BULLISH": 18000},
        outcome="held",
        outcome_label="matched the up move",
        morning_comfort_low=24700,
        morning_comfort_high=24950,
        stayed_in_range_pct=82.0,
        captured_at_ts=1234567890,
    )


def _sample_day_record() -> DayRecord:
    return DayRecord(
        trading_day="2026-05-18",
        weekday_name="Monday",
        markets={"NIFTY_INDEX": _sample_day_summary()},
        moments=[{"time": "10:30 IST", "note": "Bank Nifty led the morning rally"}],
        composed_story=["Markets opened firm.", "Bank Nifty led the move."],
        captured_at_ts=1234567890,
    )


# ── Serialisation ──────────────────────────────────────────────────────────

def test_day_record_to_from_json_round_trip():
    original = _sample_day_record()
    raw = original.to_json()
    restored = DayRecord.from_json(raw)
    assert restored.trading_day == original.trading_day
    assert restored.markets["NIFTY_INDEX"].close_price == 24890.0
    assert restored.markets["NIFTY_INDEX"].final_signal_state == "BULLISH"


def test_week_record_to_from_json_round_trip():
    wsum = MarketWeekSummary(
        market_id="NIFTY_INDEX",
        display_name="Nifty 50",
        open_monday=24700, close_friday=24890,
        high_week=24960, low_week=24580,
        change_pct_week=0.77,
        daily_states=[{"day": "Mon", "state": "BULLISH", "outcome": "held"}],
        held_count=3, missed_count=1, chop_avoided_count=1,
    )
    wr = WeekRecord(
        week_start="2026-05-18", week_end="2026-05-22",
        markets={"NIFTY_INDEX": wsum},
        moments_of_week=[],
        composed_story=["Week ended firm."],
        next_week_calendar=[],
        captured_at_ts=999,
    )
    raw = wr.to_json()
    restored = WeekRecord.from_json(raw)
    assert restored.markets["NIFTY_INDEX"].held_count == 3


# ── Historian persistence ──────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_historian_writes_day_record_under_correct_key(fake_redis):
    historian = Historian(fake_redis)
    record = _sample_day_record()
    await historian.write_day_record(record)
    raw = await fake_redis.get("day_record:NIFTY_INDEX:2026-05-18")
    assert raw is not None
    data = json.loads(raw)
    assert data["trading_day"] == "2026-05-18"
    assert data["summary"]["close_price"] == 24890.0


@pytest.mark.asyncio
async def test_historian_read_full_day_record(fake_redis):
    historian = Historian(fake_redis)
    await historian.write_day_record(_sample_day_record())
    full = await historian.read_full_day_record("2026-05-18")
    assert full is not None
    assert full["weekday_name"] == "Monday"
    assert "NIFTY_INDEX" in full["markets"]


@pytest.mark.asyncio
async def test_historian_read_returns_none_when_missing(fake_redis):
    historian = Historian(fake_redis)
    assert await historian.read_full_day_record("2099-01-01") is None


@pytest.mark.asyncio
async def test_historian_yesterday_walks_back_through_weekend(fake_redis, monkeypatch):
    """Sunday → should find Friday's DayRecord."""
    historian = Historian(fake_redis)

    # Write Friday 2026-05-15
    record = _sample_day_record()
    record.trading_day = "2026-05-15"
    record.weekday_name = "Friday"
    await historian.write_day_record(record)

    # Pretend it's Sunday 2026-05-17
    monkeypatch.setenv("MARKET_CLOCK_NOW", "2026-05-17T12:00:00+05:30")
    monkeypatch.delenv("DEV_FORCE_MARKET_OPEN", raising=False)

    yest = await historian.yesterday_record()
    assert yest is not None
    assert yest["trading_day"] == "2026-05-15"


@pytest.mark.asyncio
async def test_historian_yesterday_returns_none_when_no_records(fake_redis, monkeypatch):
    historian = Historian(fake_redis)
    monkeypatch.setenv("MARKET_CLOCK_NOW", "2026-05-18T12:00:00+05:30")
    assert await historian.yesterday_record() is None


# ── Snapshot from live data ────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_snapshot_day_from_seeded_umsv_store(fake_redis, monkeypatch):
    """Full integration: seed UMSV store → snapshot_day → record persisted."""
    from services.yug_api.umsv_store import UMSVStore
    from services.yug_api.dev_seeder import seed_once
    from services.yug_api.signal_stability import configure as configure_stab

    monkeypatch.setenv("DEV_FORCE_MARKET_OPEN", "true")
    configure_stab(fake_redis)
    store = UMSVStore(fake_redis)
    await seed_once(store)

    historian = Historian(fake_redis)
    record = await historian.snapshot_day(store)
    assert len(record.markets) == 3
    for market_id in ("NIFTY_INDEX", "BANKNIFTY_INDEX", "SENSEX_INDEX"):
        assert market_id in record.markets
        s = record.markets[market_id]
        assert s.close_price > 0
        assert s.outcome in ("held", "matched", "missed", "chop_avoided")
    assert len(record.composed_story) > 0


@pytest.mark.asyncio
async def test_snapshot_day_records_are_distinct_per_day(fake_redis, monkeypatch):
    from services.yug_api.umsv_store import UMSVStore
    from services.yug_api.dev_seeder import seed_once
    from services.yug_api.signal_stability import configure as configure_stab
    from datetime import date as _date

    monkeypatch.setenv("DEV_FORCE_MARKET_OPEN", "true")
    configure_stab(fake_redis)
    store = UMSVStore(fake_redis)
    await seed_once(store)

    historian = Historian(fake_redis)
    r1 = await historian.snapshot_day(store, day=_date(2026, 5, 18))
    r2 = await historian.snapshot_day(store, day=_date(2026, 5, 19))
    assert r1.trading_day != r2.trading_day
    assert r1.weekday_name == "Monday"
    assert r2.weekday_name == "Tuesday"


# ── WeekRecord snapshot ─────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_snapshot_week_aggregates_5_day_records(fake_redis, monkeypatch):
    from services.yug_api.umsv_store import UMSVStore
    from services.yug_api.dev_seeder import seed_once
    from services.yug_api.signal_stability import configure as configure_stab
    from datetime import date as _date

    monkeypatch.setenv("DEV_FORCE_MARKET_OPEN", "true")
    configure_stab(fake_redis)
    store = UMSVStore(fake_redis)
    await seed_once(store)

    historian = Historian(fake_redis)
    # Seed 5 day records for the week of 2026-05-18 (Mon) to 2026-05-22 (Fri)
    for i in range(5):
        await historian.snapshot_day(store, day=_date(2026, 5, 18 + i))

    record = await historian.snapshot_week(friday=_date(2026, 5, 22))
    assert record.week_start == "2026-05-18"
    assert record.week_end == "2026-05-22"
    assert len(record.markets) == 3

    for ms in record.markets.values():
        assert len(ms.daily_states) == 5
        assert ms.open_monday > 0
        assert ms.close_friday > 0


@pytest.mark.asyncio
async def test_latest_week_record_walks_back(fake_redis, monkeypatch):
    historian = Historian(fake_redis)
    wsum = MarketWeekSummary(
        market_id="NIFTY_INDEX", display_name="Nifty 50",
        open_monday=24500, close_friday=24750,
        high_week=24900, low_week=24400,
        change_pct_week=1.02,
        daily_states=[], held_count=3, missed_count=1, chop_avoided_count=1,
    )
    wr = WeekRecord(
        week_start="2026-05-11", week_end="2026-05-15",
        markets={"NIFTY_INDEX": wsum},
        moments_of_week=[], composed_story=["a"],
        next_week_calendar=[], captured_at_ts=1,
    )
    await historian.write_week_record(wr)

    monkeypatch.setenv("MARKET_CLOCK_NOW", "2026-05-17T12:00:00+05:30")
    monkeypatch.delenv("DEV_FORCE_MARKET_OPEN", raising=False)

    latest = await historian.latest_week_record()
    assert latest is not None
    assert latest.week_start == "2026-05-11"


# ── Outcome grading ───────────────────────────────────────────────────────

def test_outcome_grading_held_for_aligned_bullish():
    from services.yug_api.historian.historian import _grade_outcome
    code, _label = _grade_outcome("BULLISH", change_pct=0.6, intraday_range_pct=0.7)
    assert code == "held"


def test_outcome_grading_missed_for_opposite_call():
    from services.yug_api.historian.historian import _grade_outcome
    code, _label = _grade_outcome("BULLISH", change_pct=-0.8, intraday_range_pct=1.2)
    assert code == "missed"


def test_outcome_grading_chop_avoided_for_stand_aside_wide_day():
    from services.yug_api.historian.historian import _grade_outcome
    code, _label = _grade_outcome("STAND_ASIDE", change_pct=0.1, intraday_range_pct=1.5)
    assert code == "chop_avoided"


def test_outcome_grading_neutral_held_in_tight_range():
    from services.yug_api.historian.historian import _grade_outcome
    code, _label = _grade_outcome("NEUTRAL", change_pct=0.1, intraday_range_pct=0.4)
    assert code == "held"
