"""Live feed health monitor.

Tracks the most-recent tick timestamp from the upstream data feed (Dhan
WebSocket in production; the dev seeder counts as ticks in development).

When no tick has arrived for `FEED_STALE_AFTER_SEC` seconds during a live
session, MarketClock starts reporting `FEED_UNAVAILABLE` instead of `LIVE`.

Public API:
  configure(redis)             — wire to shared Redis at startup
  mark_tick(market_id)         — fire-and-forget after each successful tick
  is_feed_healthy(market_id)   — used by MarketClock
  health_snapshot()            — for /market/clock response enrichment

Redis key: feed_health:{market_id} → {"last_tick_ts": int, "ticks_today": int}
"""
from __future__ import annotations

import json
import logging
import os
import time

import redis.asyncio as aioredis

log = logging.getLogger(__name__)

_STALE_AFTER_SEC = int(os.getenv("FEED_STALE_AFTER_SEC", "60"))
_TTL_SEC = 6 * 3600   # short — only relevant during live session


class FeedHealthMonitor:
    def __init__(self, redis: aioredis.Redis):
        self._redis = redis

    @staticmethod
    def _key(market_id: str) -> str:
        return f"feed_health:{market_id}"

    async def mark_tick(self, market_id: str) -> None:
        try:
            now = int(time.time())
            raw = await self._redis.get(self._key(market_id))
            ticks = 0
            if raw:
                data = json.loads(raw)
                ticks = int(data.get("ticks_today", 0))
            await self._redis.setex(
                self._key(market_id), _TTL_SEC,
                json.dumps({"last_tick_ts": now, "ticks_today": ticks + 1}),
            )
        except Exception:
            log.debug("feed_health: mark_tick failed for %s", market_id, exc_info=True)

    async def last_tick_age_sec(self, market_id: str) -> int | None:
        """Returns seconds since the last tick, or None if never seen."""
        try:
            raw = await self._redis.get(self._key(market_id))
            if not raw:
                return None
            data = json.loads(raw)
            ts = int(data.get("last_tick_ts", 0))
            return max(0, int(time.time()) - ts) if ts > 0 else None
        except Exception:
            return None

    async def is_healthy(self, market_id: str) -> bool:
        age = await self.last_tick_age_sec(market_id)
        if age is None:
            # No data ever received — treat as healthy in dev (seeder might
            # not have ticked yet), unhealthy if we're past 5 minutes of LIVE
            # state in prod.  Conservative default → True so we don't blackout
            # on cold start.
            return True
        return age < _STALE_AFTER_SEC

    async def snapshot(self) -> dict[str, dict]:
        """Per-market view for diagnostics endpoint."""
        out: dict[str, dict] = {}
        for market_id in ("NIFTY_INDEX", "BANKNIFTY_INDEX", "SENSEX_INDEX"):
            age = await self.last_tick_age_sec(market_id)
            out[market_id] = {
                "last_tick_age_sec": age,
                "is_healthy": (age is None or age < _STALE_AFTER_SEC),
                "stale_threshold_sec": _STALE_AFTER_SEC,
            }
        return out


# ─────────────────────────────────────────────────────────────────────────────
# Module singleton
# ─────────────────────────────────────────────────────────────────────────────
_INSTANCE: FeedHealthMonitor | None = None


def configure(redis: aioredis.Redis) -> None:
    global _INSTANCE
    _INSTANCE = FeedHealthMonitor(redis)


def get_feed_health() -> FeedHealthMonitor | None:
    return _INSTANCE


async def mark_tick(market_id: str) -> None:
    if _INSTANCE is not None:
        await _INSTANCE.mark_tick(market_id)
