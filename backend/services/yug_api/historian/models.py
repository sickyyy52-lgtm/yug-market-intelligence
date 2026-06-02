"""Historian data models.

DayRecord and WeekRecord are immutable, append-only snapshots.  They are
written ONCE per trading day / week and never mutated.  This is the
substrate that makes "yesterday's brief" real instead of stub text.

Storage keys (Redis):
  day_record:{market_id}:{trading_day_iso}   → DayRecord JSON
  week_record:{week_start_iso}                → WeekRecord JSON
  brief:{date_iso}                            → pre-rendered brief JSON
  overnight_cues:{date_iso}                   → fetched cues JSON
"""
from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from typing import Any


# ─────────────────────────────────────────────────────────────────────────────
# DayRecord — single market, single trading day
# ─────────────────────────────────────────────────────────────────────────────

@dataclass
class MarketDaySummary:
    """Per-market summary captured at 15:35 IST on a trading day."""
    market_id: str
    display_name: str

    # OHLC for the trading day
    open_price:  float
    high_price:  float
    low_price:   float
    close_price: float
    change_pct:  float

    # Yug's signal evolution through the day
    final_signal_state: str          # final stable state at close
    transitions: list[dict[str, Any]]  # list of {from, to, ts, persisted_sec}
    states_held: dict[str, int]        # seconds spent in each state

    # Outcome grading vs reality
    outcome:       str   # "held" | "missed" | "chop_avoided"
    outcome_label: str   # short human label

    # Comfort range at session start vs. how the day actually moved
    morning_comfort_low:  float
    morning_comfort_high: float
    stayed_in_range_pct:  float   # % of session price held inside range

    captured_at_ts: int


@dataclass
class DayRecord:
    """All three markets' summaries for a single trading day."""
    trading_day:    str   # ISO date e.g. "2026-05-19"
    weekday_name:   str   # "Tuesday"
    markets:        dict[str, MarketDaySummary]
    moments:        list[dict[str, Any]]   # significant intraday events
    composed_story: list[str]              # 3–5 sentence narrative
    captured_at_ts: int

    def to_json(self) -> str:
        d = asdict(self)
        return json.dumps(d)

    @classmethod
    def from_json(cls, raw: str) -> "DayRecord":
        data = json.loads(raw)
        # Rebuild MarketDaySummary instances from nested dicts
        data["markets"] = {
            m: MarketDaySummary(**summary)
            for m, summary in data.get("markets", {}).items()
        }
        return cls(**data)


# ─────────────────────────────────────────────────────────────────────────────
# WeekRecord — Monday → Friday summary, written Friday 15:35 IST
# ─────────────────────────────────────────────────────────────────────────────

@dataclass
class MarketWeekSummary:
    market_id:    str
    display_name: str

    open_monday:    float
    close_friday:   float
    high_week:      float
    low_week:       float
    change_pct_week: float

    # Per-day state history for the week (short labels)
    daily_states: list[dict[str, Any]]   # [{day:"Mon", state, outcome}, ...]
    held_count:   int
    missed_count: int
    chop_avoided_count: int


@dataclass
class WeekRecord:
    """Captured Friday 15:35 IST for the trading week just ended."""
    week_start:    str   # ISO date Monday
    week_end:      str   # ISO date Friday
    markets:       dict[str, MarketWeekSummary]
    moments_of_week:  list[dict[str, Any]]
    composed_story:   list[str]
    next_week_calendar: list[dict[str, Any]]   # known events for next week
    captured_at_ts: int

    def to_json(self) -> str:
        return json.dumps(asdict(self))

    @classmethod
    def from_json(cls, raw: str) -> "WeekRecord":
        data = json.loads(raw)
        data["markets"] = {
            m: MarketWeekSummary(**summary)
            for m, summary in data.get("markets", {}).items()
        }
        return cls(**data)
