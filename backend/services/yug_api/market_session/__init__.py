"""Market Session Intelligence — Layer 0 of Yug.

Single arbiter of "is the market alive right now".  Every other service
consults this before reading or writing signals.

Public API:
  get_clock()                  → MarketClock singleton
  SessionState                 → enum of all 9+ session states
  WRITABLE_STATES              → states that permit signal writes
  build_session_id(market,...) → session ownership token
"""
from .clock import (
    LIVE_FACING_STATES,
    MarketClock,
    SessionState,
    STATE_LABELS,
    WRITABLE_STATES,
    get_clock,
)
from .session_id import build_session_id, is_same_session, parse_session_id

__all__ = [
    "MarketClock",
    "SessionState",
    "STATE_LABELS",
    "WRITABLE_STATES",
    "LIVE_FACING_STATES",
    "get_clock",
    "build_session_id",
    "parse_session_id",
    "is_same_session",
]
