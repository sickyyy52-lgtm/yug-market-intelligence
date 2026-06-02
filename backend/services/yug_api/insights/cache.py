"""Redis cache for daily-locked insights.

Storage shape:
  insight:{market}:{day_iso} → JSON {
      "headline":     str,
      "what_today":   list[str],    # 2-3 bullets, narrative
      "what_to_watch": list[str],   # 2-3 bullets for next session
      "concept":      {"title": str, "body": str},
      "source":       "gemini_locked" | "static_fallback",
      "generated_at": unix_seconds,
      "day_iso":      str,
  }

TTL: 36 h — survives weekends without an extra refresh.
"""
from __future__ import annotations

import json
import logging
import time
from datetime import date
from typing import Any

import redis.asyncio as aioredis

from ..market_session import MarketClock

log = logging.getLogger(__name__)

_TTL_SEC = 36 * 3600
MARKETS = ("NIFTY_INDEX", "BANKNIFTY_INDEX", "SENSEX_INDEX")


def _key(market: str, day_iso: str) -> str:
    return f"insight:{market}:{day_iso}"


def today_key_part() -> str:
    """Return the IST trading-day ISO string used as the cache key suffix."""
    return MarketClock.now_ist().date().isoformat()


async def read_insights(
    redis: aioredis.Redis,
    market: str,
    day_iso: str | None = None,
) -> dict[str, Any] | None:
    """Return the locked insight blob for a market on a given day.

    Defaults to today (IST).  Returns None when absent — caller may render
    a static fallback or skip the section entirely.
    """
    day_iso = day_iso or today_key_part()
    try:
        raw = await redis.get(_key(market, day_iso))
        return json.loads(raw) if raw else None
    except Exception:
        log.debug("insights.cache: read failed for %s/%s",
                  market, day_iso, exc_info=True)
        return None


async def read_all_today(redis: aioredis.Redis) -> dict[str, dict[str, Any] | None]:
    """Bulk read of today's insights for every market."""
    day_iso = today_key_part()
    return {m: await read_insights(redis, m, day_iso) for m in MARKETS}


async def store_insights(
    redis: aioredis.Redis,
    market: str,
    insight: dict[str, Any],
    *,
    day_iso: str | None = None,
) -> None:
    """Write the locked insight blob.  Stamps day_iso + generated_at."""
    day_iso = day_iso or today_key_part()
    stamped = dict(insight)
    stamped.setdefault("day_iso", day_iso)
    stamped.setdefault("generated_at", int(time.time()))
    try:
        await redis.setex(_key(market, day_iso), _TTL_SEC, json.dumps(stamped))
    except Exception:
        log.exception("insights.cache: store failed for %s/%s", market, day_iso)
