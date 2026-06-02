"""Event calendar — known high-impact events (RBI policy, FOMC, budget).

Yug uses this to fire `EVENT_BLACKOUT` 15 minutes before each event and
clear 15 minutes after.  During blackout:
  · Signal store rejects writes (defense in depth)
  · Stability layer refuses to flip
  · Frontend shows a calm "paused for scheduled event" shell

The calendar is a hand-curated JSON file refreshed annually.  Admin can
override per-event via Redis if a date moves.
"""
from .calendar import (
    EventInfo,
    active_blackout,
    is_in_blackout,
    next_event_within,
    load_calendar,
)

__all__ = [
    "EventInfo",
    "active_blackout",
    "is_in_blackout",
    "next_event_within",
    "load_calendar",
]
