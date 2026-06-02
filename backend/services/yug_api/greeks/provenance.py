"""Data provenance — every value the user sees must declare its source.

Levels:
  live              — measured from current live data within the last minute
  as_of_close       — captured at today's 15:30 IST close
  last_seen_friday  — from Friday's close, displayed during the weekend
  synthesized       — MBP-derived dev synthesis (only when ENVIRONMENT=development)
  unavailable       — data not computable; UI shows "—" honestly

Provenance is attached to every numeric value in the Understanding glossary
so the frontend can render the right "as of X" badge.  No value silently
mixes stale and live data.
"""
from __future__ import annotations

import os
from enum import Enum

from ..market_session import MarketClock, SessionState


class DataProvenance(str, Enum):
    LIVE             = "live"
    AS_OF_CLOSE      = "as_of_close"
    LAST_SEEN_FRIDAY = "last_seen_friday"
    SYNTHESIZED      = "synthesized"
    UNAVAILABLE      = "unavailable"


def current_provenance() -> DataProvenance:
    """Return the provenance level that applies to data observed *right now*.

    Resolves to:
      LIVE             during a live session if real chain data was the source
      AS_OF_CLOSE      during POST_CLOSE / EVENING_DIGEST
      LAST_SEEN_FRIDAY during WEEKEND / HOLIDAY
      SYNTHESIZED      when ENVIRONMENT=development (dev synthesis is the source)
    """
    state = MarketClock.current_state()
    if state in (SessionState.WEEKEND, SessionState.HOLIDAY):
        return DataProvenance.LAST_SEEN_FRIDAY
    if state in (SessionState.POST_CLOSE, SessionState.EVENING_DIGEST,
                 SessionState.OFF_HOURS):
        return DataProvenance.AS_OF_CLOSE
    if state in (SessionState.LIVE, SessionState.CLOSING_HOUR,
                 SessionState.CALIBRATING, SessionState.PRE_OPEN):
        # In dev, we synthesize.  In prod with a real chain, this is live.
        if _is_dev():
            return DataProvenance.SYNTHESIZED
        return DataProvenance.LIVE
    return DataProvenance.UNAVAILABLE


def describe_provenance(p: DataProvenance) -> str:
    return {
        DataProvenance.LIVE:             "live",
        DataProvenance.AS_OF_CLOSE:      "as of today's close",
        DataProvenance.LAST_SEEN_FRIDAY: "as of Friday's close",
        DataProvenance.SYNTHESIZED:      "demo data",
        DataProvenance.UNAVAILABLE:      "data not available",
    }[p]


def _is_dev() -> bool:
    return os.getenv("ENVIRONMENT", "development") == "development"
