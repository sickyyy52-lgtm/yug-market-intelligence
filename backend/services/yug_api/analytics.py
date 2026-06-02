"""Lightweight Redis-based analytics event tracker.

All events are stored as Redis sorted sets keyed by date (UTC).
This keeps the data queryable without an external analytics service.

Key structure:
  analytics:daily:{YYYY-MM-DD}:{event_name}  →  sorted set {user_id: timestamp}
  analytics:totals:{event_name}              →  integer counter (INCR)

Tracked events:
  signup           — first successful account creation for a new user
  login            — every successful password/OAuth token issuance
  signal_viewed    — user opened the Clarity screen (via /api/v1/signal/*)
  brief_opened     — user fetched their Daily Brief
  plan_created     — user created a Trade Plan
  ws_connected     — WebSocket session established
  push_subscribed  — push subscription registered

Retention:
  Daily sorted sets expire after 90 days (BETA_ANALYTICS_RETENTION_DAYS).
  Total counters never expire.
"""
from __future__ import annotations

import logging
import time
from datetime import datetime, timezone

import redis.asyncio as aioredis

log = logging.getLogger(__name__)

_RETENTION_DAYS = 90
_RETENTION_SECONDS = _RETENTION_DAYS * 86400


def _daily_key(event: str) -> str:
    date_str = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    return f"analytics:daily:{date_str}:{event}"


def _total_key(event: str) -> str:
    return f"analytics:totals:{event}"


async def track(event: str, user_id: str, redis: aioredis.Redis) -> None:
    """Record an event for a user. Fire-and-forget — never raises."""
    try:
        now = time.time()
        daily_key = _daily_key(event)
        pipe = redis.pipeline()
        pipe.zadd(daily_key, {user_id: now})
        pipe.expire(daily_key, _RETENTION_SECONDS)
        pipe.incr(_total_key(event))
        await pipe.execute()
    except Exception:
        # Analytics must never break the request
        log.debug("analytics.track error for event=%s user=%s", event, user_id, exc_info=True)


async def daily_counts(redis: aioredis.Redis, date_str: str | None = None) -> dict[str, int]:
    """Return unique-user counts for all events on a given date (default: today)."""
    if date_str is None:
        date_str = datetime.now(timezone.utc).strftime("%Y-%m-%d")

    pattern = f"analytics:daily:{date_str}:*"
    result: dict[str, int] = {}
    async for key in redis.scan_iter(match=pattern):
        event = key.split(":")[-1]
        count = await redis.zcard(key)
        result[event] = count
    return result


async def total_counts(redis: aioredis.Redis) -> dict[str, int]:
    """Return all-time total counts for every tracked event."""
    pattern = "analytics:totals:*"
    result: dict[str, int] = {}
    async for key in redis.scan_iter(match=pattern):
        event = key.split(":")[-1]
        val = await redis.get(key)
        result[event] = int(val) if val else 0
    return result
