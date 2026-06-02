"""Historian service — captures + retrieves DayRecord and WeekRecord.

Lifecycle:
  · 15:35 IST every trading day → snapshot_day(trading_day)
  · 15:35 IST every Friday      → snapshot_week(week_start)
  · 07:45 IST every trading day → pre-render the daily brief

All writes go through `set_force()` on the UMSV store (or direct Redis writes
for archive keys) because the MarketClock guard blocks regular writes at 15:35.

Reads are session-aware: `get_yesterday_for_today()` returns the most-recent
DayRecord prior to the current trading day.
"""
from __future__ import annotations

import json
import logging
import random
import time
from datetime import date, datetime, timedelta  # noqa: F401
from typing import Any

import redis.asyncio as aioredis

from ..market_session import MarketClock
from ..mbp_registry import all_market_ids, get_profile
from .models import (
    DayRecord, MarketDaySummary, MarketWeekSummary, WeekRecord,
)

log = logging.getLogger(__name__)


# ─────────────────────────────────────────────────────────────────────────────
# Outcome grading
# ─────────────────────────────────────────────────────────────────────────────

def _grade_outcome(final_state: str, change_pct: float, intraday_range_pct: float) -> tuple[str, str]:
    """Return (outcome_code, outcome_label).

    held         — Yug's directional call agreed with where the day landed
    matched      — Yug said NEUTRAL/STAND_ASIDE and the day was indeed quiet
    missed       — Yug's directional call was opposite reality
    chop_avoided — Yug said STAND_ASIDE and the day had wide range
    """
    if final_state == "BULLISH":
        if change_pct > 0.20:
            return "held", "matched the up move"
        if change_pct < -0.30:
            return "missed", "missed — closed down"
        return "matched", "ranged near flat"

    if final_state == "BEARISH":
        if change_pct < -0.20:
            return "held", "matched the down move"
        if change_pct > 0.30:
            return "missed", "missed — closed up"
        return "matched", "ranged near flat"

    if final_state == "NEUTRAL":
        if abs(change_pct) < 0.35:
            return "held", "matched the range"
        return "missed", "day broke range"

    # STAND_ASIDE
    if intraday_range_pct > 1.0:
        return "chop_avoided", "chop avoided — wide intraday swings"
    return "matched", "ranged narrowly — sit-out vindicated"


# ─────────────────────────────────────────────────────────────────────────────
# Historian
# ─────────────────────────────────────────────────────────────────────────────

class Historian:
    """Single instance per process.  Configure once with the shared Redis client."""

    # Redis key TTLs — DayRecord persists 400 days, WeekRecord 1 year.
    _DAY_TTL_SEC  = 400 * 24 * 3600
    _WEEK_TTL_SEC = 365 * 24 * 3600
    _BRIEF_TTL_SEC = 2 * 24 * 3600     # tomorrow's brief auto-expires next day

    def __init__(self, redis: aioredis.Redis):
        self._redis = redis

    # ── key helpers ─────────────────────────────────────────────────────────
    @staticmethod
    def _day_key(market_id: str, day_iso: str) -> str:
        return f"day_record:{market_id}:{day_iso}"

    @staticmethod
    def _week_key(week_start_iso: str) -> str:
        return f"week_record:{week_start_iso}"

    @staticmethod
    def _brief_key(day_iso: str) -> str:
        return f"brief:{day_iso}"

    @staticmethod
    def _cues_key(day_iso: str) -> str:
        return f"overnight_cues:{day_iso}"

    # ── Day record persistence ────────────────────────────────────────────
    async def write_day_record(self, record: DayRecord) -> None:
        """Append-only write of the full day's record (per market under separate keys)."""
        for market_id, summary in record.markets.items():
            key = self._day_key(market_id, record.trading_day)
            payload = {"trading_day": record.trading_day,
                       "weekday_name": record.weekday_name,
                       "summary": _asdict(summary),
                       "moments": record.moments,
                       "composed_story": record.composed_story,
                       "captured_at_ts": record.captured_at_ts}
            await self._redis.setex(key, self._DAY_TTL_SEC, json.dumps(payload))
            log.info("historian: wrote %s", key)

    async def read_day_record_for(self, market_id: str, day_iso: str) -> dict | None:
        raw = await self._redis.get(self._day_key(market_id, day_iso))
        return json.loads(raw) if raw else None

    async def read_full_day_record(self, day_iso: str) -> dict | None:
        """Re-assemble all three markets for a given day."""
        parts = {}
        story = []
        moments = []
        weekday_name = ""
        captured_at_ts = 0
        for market_id in all_market_ids():
            r = await self.read_day_record_for(market_id, day_iso)
            if r:
                parts[market_id] = r["summary"]
                story = r.get("composed_story", [])
                moments = r.get("moments", [])
                weekday_name = r.get("weekday_name", "")
                captured_at_ts = r.get("captured_at_ts", 0)
        if not parts:
            return None
        return {
            "trading_day":    day_iso,
            "weekday_name":   weekday_name,
            "markets":        parts,
            "composed_story": story,
            "moments":        moments,
            "captured_at_ts": captured_at_ts,
        }

    # ── Yesterday lookup ──────────────────────────────────────────────────
    async def yesterday_record(self) -> dict | None:
        """Return the most-recent DayRecord the user should see as "yesterday".

        Semantics:
          · Weekday (trading day)  → previous trading day's record
          · Weekend / holiday      → most recent trading day's record
                                     (Friday's record on Saturday/Sunday)
        """
        today = MarketClock.now_ist().date()

        if MarketClock._is_trading_day(today):
            # Today is a trading day in progress → yesterday is the prior trading day.
            candidate = today - timedelta(days=1)
        else:
            # Weekend/holiday → start from today and walk back (the most recent
            # trading day is what the user thinks of as "yesterday").
            candidate = today

        for _ in range(10):
            if MarketClock._is_trading_day(candidate):
                rec = await self.read_full_day_record(candidate.isoformat())
                if rec:
                    return rec
            candidate -= timedelta(days=1)
        return None

    # ── Week record persistence ───────────────────────────────────────────
    async def write_week_record(self, record: WeekRecord) -> None:
        await self._redis.setex(
            self._week_key(record.week_start),
            self._WEEK_TTL_SEC,
            record.to_json(),
        )
        log.info("historian: wrote week_record:%s", record.week_start)

    async def read_week_record(self, week_start_iso: str) -> WeekRecord | None:
        raw = await self._redis.get(self._week_key(week_start_iso))
        return WeekRecord.from_json(raw) if raw else None

    async def latest_week_record(self) -> WeekRecord | None:
        """Find the most recent week_record (walk back up to 8 weeks)."""
        today = MarketClock.now_ist().date()
        # Most recent Monday before or equal to today
        monday = today - timedelta(days=today.weekday())
        for _ in range(8):
            rec = await self.read_week_record(monday.isoformat())
            if rec:
                return rec
            monday -= timedelta(days=7)
        return None

    # ── Brief pre-render persistence ──────────────────────────────────────
    async def write_prerendered_brief(self, day_iso: str, brief: dict) -> None:
        await self._redis.setex(
            self._brief_key(day_iso), self._BRIEF_TTL_SEC, json.dumps(brief),
        )
        log.info("historian: pre-rendered brief for %s", day_iso)

    async def read_prerendered_brief(self, day_iso: str) -> dict | None:
        raw = await self._redis.get(self._brief_key(day_iso))
        return json.loads(raw) if raw else None

    # ── Overnight cues persistence ────────────────────────────────────────
    async def write_overnight_cues(self, day_iso: str, cues: dict) -> None:
        await self._redis.setex(self._cues_key(day_iso), 24 * 3600, json.dumps(cues))

    async def read_overnight_cues(self, day_iso: str) -> dict | None:
        raw = await self._redis.get(self._cues_key(day_iso))
        return json.loads(raw) if raw else None

    # ── Snapshot a day from current UMSV store + stable signal ────────────
    async def snapshot_day(self, umsv_store, day: date | None = None) -> DayRecord:
        """Build a DayRecord for the given (or current) trading day from the
        current UMSV store + stabilizer transition history."""
        from .composer import compose_day_story

        target_day = day or MarketClock.trading_day() or MarketClock.now_ist().date()
        day_iso = target_day.isoformat()
        weekday_name = target_day.strftime("%A")

        market_summaries: dict[str, MarketDaySummary] = {}
        for market_id in all_market_ids():
            profile = get_profile(market_id)
            umsv = await umsv_store.get(market_id) or {}

            # Read stabilizer state to extract transitions
            transitions = []
            states_held: dict[str, int] = {}
            try:
                raw_state = await self._redis.get(f"stable_signal:{market_id}")
                if raw_state:
                    state_data = json.loads(raw_state)
                    transitions = state_data.get("transition_history", [])
                    # Best-effort approximation of time held in each state
                    states_held = _compute_states_held(transitions,
                                                       state_data.get("displayed_state",
                                                                      umsv.get("signal_state", "NEUTRAL")))
            except Exception:
                pass

            close_price = float(umsv.get("spot", profile.spot_baseline))
            change_pct = float(umsv.get("spot_change_pct", 0.0))

            # Approximate OHLC from the close + daily move %
            # In production, these come from a real tick aggregator.
            rng = random.Random(hash(f"{market_id}|{day_iso}") & 0xFFFFFFFF)
            day_range = profile.typical_daily_move_pct * close_price / 100
            open_price = close_price - change_pct * close_price / 100
            high_price = max(open_price, close_price) + day_range * rng.uniform(0.2, 0.6)
            low_price  = min(open_price, close_price) - day_range * rng.uniform(0.2, 0.6)

            intraday_range_pct = (high_price - low_price) / close_price * 100

            final_state = umsv.get("signal_state", "NEUTRAL")
            outcome_code, outcome_label = _grade_outcome(final_state, change_pct, intraday_range_pct)

            cr_low  = float(umsv.get("comfort_range_low",  open_price * 0.992))
            cr_high = float(umsv.get("comfort_range_high", open_price * 1.008))

            # Approximate % of session inside the range — in production from
            # tick aggregator.  Stub here: derived from whether close is inside.
            stayed_in_range_pct = 78.0 if cr_low <= close_price <= cr_high else 45.0

            market_summaries[market_id] = MarketDaySummary(
                market_id=market_id,
                display_name=profile.display_name,
                open_price=round(open_price, 2),
                high_price=round(high_price, 2),
                low_price=round(low_price, 2),
                close_price=round(close_price, 2),
                change_pct=round(change_pct, 2),
                final_signal_state=final_state,
                transitions=transitions,
                states_held=states_held,
                outcome=outcome_code,
                outcome_label=outcome_label,
                morning_comfort_low=round(cr_low, 2),
                morning_comfort_high=round(cr_high, 2),
                stayed_in_range_pct=round(stayed_in_range_pct, 1),
                captured_at_ts=int(time.time()),
            )

        moments = _derive_moments(market_summaries)
        story = compose_day_story(market_summaries, moments)

        record = DayRecord(
            trading_day=day_iso,
            weekday_name=weekday_name,
            markets=market_summaries,
            moments=moments,
            composed_story=story,
            captured_at_ts=int(time.time()),
        )
        await self.write_day_record(record)
        return record

    # ── Snapshot a week ─────────────────────────────────────────────────
    async def snapshot_week(self, friday: date | None = None) -> WeekRecord:
        from .composer import compose_week_story

        end = friday or MarketClock.now_ist().date()
        # Walk back to that week's Monday
        start = end - timedelta(days=end.weekday())
        week_days = [start + timedelta(days=i) for i in range(5)]

        market_summaries: dict[str, MarketWeekSummary] = {}
        moments_of_week: list[dict[str, Any]] = []

        for market_id in all_market_ids():
            profile = get_profile(market_id)
            daily_states = []
            held_count = missed_count = chop_count = 0
            opens, closes, highs, lows = [], [], [], []

            for d in week_days:
                rec = await self.read_day_record_for(market_id, d.isoformat())
                if not rec:
                    continue
                s = rec["summary"]
                opens.append(s["open_price"])
                closes.append(s["close_price"])
                highs.append(s["high_price"])
                lows.append(s["low_price"])
                daily_states.append({
                    "day": d.strftime("%a"),
                    "date": d.isoformat(),
                    "state": s["final_signal_state"],
                    "outcome": s["outcome"],
                    "close": s["close_price"],
                    "change_pct": s["change_pct"],
                })
                if s["outcome"] == "held":         held_count += 1
                if s["outcome"] == "missed":       missed_count += 1
                if s["outcome"] == "chop_avoided": chop_count += 1

            if not opens:
                # No DayRecords for this market — skip (first week with Yug)
                continue

            week_change = (closes[-1] - opens[0]) / opens[0] * 100 if opens[0] else 0.0
            market_summaries[market_id] = MarketWeekSummary(
                market_id=market_id,
                display_name=profile.display_name,
                open_monday=opens[0],
                close_friday=closes[-1],
                high_week=max(highs),
                low_week=min(lows),
                change_pct_week=round(week_change, 2),
                daily_states=daily_states,
                held_count=held_count,
                missed_count=missed_count,
                chop_avoided_count=chop_count,
            )

        story = compose_week_story(market_summaries)
        record = WeekRecord(
            week_start=start.isoformat(),
            week_end=(start + timedelta(days=4)).isoformat(),
            markets=market_summaries,
            moments_of_week=moments_of_week,
            composed_story=story,
            next_week_calendar=[],   # CP5 will populate this
            captured_at_ts=int(time.time()),
        )
        await self.write_week_record(record)
        return record


# ─────────────────────────────────────────────────────────────────────────────
# Helpers
# ─────────────────────────────────────────────────────────────────────────────

def _asdict(obj) -> dict:
    """Dataclass → plain dict, handling nested fields."""
    from dataclasses import asdict
    return asdict(obj)


def _compute_states_held(transitions: list[dict], final_state: str) -> dict[str, int]:
    """Estimate seconds spent in each state given transition list.  Best-effort."""
    held: dict[str, int] = {}
    if not transitions:
        held[final_state] = 6 * 3600   # whole session in one state
        return held
    sorted_t = sorted(transitions, key=lambda t: t.get("ts", 0))
    # Time before first transition was spent in `from` of that first transition
    held[sorted_t[0].get("from", "NEUTRAL")] = int(sorted_t[0].get("ts", 0))
    for i in range(len(sorted_t) - 1):
        s = sorted_t[i].get("to", "NEUTRAL")
        dt = max(0, int(sorted_t[i + 1].get("ts", 0) - sorted_t[i].get("ts", 0)))
        held[s] = held.get(s, 0) + dt
    return held


def _derive_moments(market_summaries: dict[str, MarketDaySummary]) -> list[dict[str, Any]]:
    """Build a list of "key moments" from per-market transitions."""
    moments: list[dict[str, Any]] = []
    for market_id, s in market_summaries.items():
        for t in s.transitions[:3]:   # cap at 3 moments per market
            from_ts = t.get("ts", 0)
            iso = datetime.fromtimestamp(from_ts).strftime("%H:%M IST") if from_ts else "—"
            moments.append({
                "time": iso,
                "market": s.market_id,
                "note": f"{s.display_name} shifted {t.get('from', '?')} → {t.get('to', '?')}",
            })
    # Sort by time string (approximate; good enough for display)
    moments.sort(key=lambda m: m.get("time", ""))
    return moments[:6]


# ─────────────────────────────────────────────────────────────────────────────
# Module-level singleton accessor
# ─────────────────────────────────────────────────────────────────────────────
_HISTORIAN: Historian | None = None


def configure(redis: aioredis.Redis) -> None:
    """Wire the Historian to the shared Redis client at app startup."""
    global _HISTORIAN
    _HISTORIAN = Historian(redis)


def get_historian() -> Historian:
    if _HISTORIAN is None:
        raise RuntimeError("Historian not configured. Call historian.configure(redis) at startup.")
    return _HISTORIAN
