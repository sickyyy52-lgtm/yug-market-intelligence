"""Event calendar loader + blackout window detection.

Public API:
  load_calendar(year)              → cached list[EventInfo]
  is_in_blackout(now)              → bool
  active_blackout(now)             → EventInfo | None
  next_event_within(now, minutes)  → EventInfo | None (upcoming events for advance UI warnings)

Blackout window:
  start = event.ts_ist  −  BLACKOUT_BEFORE_MIN (default 15 min)
  end   = event.ts_ist  +  BLACKOUT_AFTER_MIN  (default 15 min)
"""
from __future__ import annotations

import json
import logging
import os
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

log = logging.getLogger(__name__)
IST = ZoneInfo("Asia/Kolkata")

_BEFORE_MIN = int(os.getenv("EVENT_BLACKOUT_BEFORE_MIN", "15"))
_AFTER_MIN  = int(os.getenv("EVENT_BLACKOUT_AFTER_MIN",  "15"))

_CACHE: dict[int, list["EventInfo"]] = {}


@dataclass(frozen=True)
class EventInfo:
    name:     str
    category: str         # "RBI" | "FED" | "BUDGET"
    ts_ist:   datetime    # tz-aware IST
    affected_markets: tuple[str, ...]

    def blackout_window(self) -> tuple[datetime, datetime]:
        return (
            self.ts_ist - timedelta(minutes=_BEFORE_MIN),
            self.ts_ist + timedelta(minutes=_AFTER_MIN),
        )

    def covers_market(self, market_id: str) -> bool:
        return not self.affected_markets or market_id in self.affected_markets


def _calendar_path(year: int) -> Path:
    return Path(__file__).parent / f"events_{year}.json"


def load_calendar(year: int) -> list[EventInfo]:
    if year in _CACHE:
        return _CACHE[year]

    path = _calendar_path(year)
    if not path.exists():
        log.warning("events: no calendar file for year %d at %s", year, path)
        _CACHE[year] = []
        return []

    try:
        data = json.loads(path.read_text())
    except Exception:
        log.exception("events: failed to parse %s", path)
        _CACHE[year] = []
        return []

    out: list[EventInfo] = []
    for raw in data.get("events", []):
        try:
            d = raw["date"]
            t = raw.get("time", "00:00")
            ts = datetime.fromisoformat(f"{d}T{t}:00").replace(tzinfo=IST)
            out.append(EventInfo(
                name=raw["name"],
                category=raw.get("category", "EVENT"),
                ts_ist=ts,
                affected_markets=tuple(raw.get("affected_markets") or []),
            ))
        except Exception as e:
            log.error("events: skipping malformed entry %s — %s", raw, e)

    out.sort(key=lambda e: e.ts_ist)
    _CACHE[year] = out
    return out


# ─────────────────────────────────────────────────────────────────────────────

def _default_now() -> datetime:
    """Source of "now" that honours MARKET_CLOCK_NOW test override."""
    # Lazy import to avoid circular dep at module load time
    from ..market_session import MarketClock
    return MarketClock.now_ist()


def active_blackout(now: datetime | None = None,
                    market_id: str | None = None) -> EventInfo | None:
    """Return the EventInfo whose blackout window contains `now`, or None.

    If `market_id` is given, only events affecting that market are considered.
    """
    if now is None:
        now = _default_now()
    # Only look in the current year (events can cross midnight; we check year ±1)
    candidates = load_calendar(now.year)
    if not candidates:
        return None
    for event in candidates:
        if market_id is not None and not event.covers_market(market_id):
            continue
        start, end = event.blackout_window()
        if start <= now <= end:
            return event
    return None


def is_in_blackout(now: datetime | None = None,
                   market_id: str | None = None) -> bool:
    return active_blackout(now, market_id) is not None


def next_event_within(now: datetime | None = None,
                      minutes: int = 60,
                      market_id: str | None = None) -> EventInfo | None:
    """Upcoming event whose blackout window starts within `minutes` from now.

    Used by the frontend to show "RBI policy in 12 minutes — Yug will pause."
    """
    if now is None:
        now = _default_now()
    horizon = now + timedelta(minutes=minutes)
    events = load_calendar(now.year)
    for event in events:
        start, _end = event.blackout_window()
        if market_id is not None and not event.covers_market(market_id):
            continue
        if start <= horizon and start > now:
            return event
    return None
