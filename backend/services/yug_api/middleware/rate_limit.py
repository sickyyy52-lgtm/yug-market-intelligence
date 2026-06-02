"""Redis sliding-window rate limiter.

Algorithm: sorted set per (subject, endpoint).
  - Score  = timestamp_ms
  - Member = uuid (deduplicates rapid concurrent requests)
  - On each request: ZREMRANGEBYSCORE(0, now-window_ms), ZCARD, compare with limit.

Tier limits (requests per minute):
  beta          60   2 WS connections
  free          30   1 WS connection
  pro           300  5 WS connections
  institutional 3000 50 WS connections

Rate limit headers added to every response:
  X-RateLimit-Limit, X-RateLimit-Remaining, X-RateLimit-Reset
"""
from __future__ import annotations

import time
import uuid
from typing import Any

import redis.asyncio as aioredis
from fastapi import HTTPException, Request, Response, status

# ── Tier configuration ────────────────────────────────────────────────────────

_TIER_RPM: dict[str, int] = {
    "beta": 60,
    "free": 30,
    "pro": 300,
    "institutional": 3000,
}

_TIER_WS_CONNECTIONS: dict[str, int] = {
    "beta": 2,
    "free": 1,
    "pro": 5,
    "institutional": 50,
}

_WINDOW_SECONDS = 60


def get_rpm_limit(tier: str) -> int:
    return _TIER_RPM.get(tier, _TIER_RPM["beta"])


def get_ws_limit(tier: str) -> int:
    return _TIER_WS_CONNECTIONS.get(tier, _TIER_WS_CONNECTIONS["beta"])


# ── Core sliding window ───────────────────────────────────────────────────────

async def check_rate_limit(
    subject: str,           # user_id or IP
    endpoint: str,          # e.g. "signal" or "global"
    limit: int,
    redis: aioredis.Redis,
    window_seconds: int = _WINDOW_SECONDS,
) -> tuple[bool, int, int]:
    """Check and record a request against the rate limit.

    Returns (allowed, remaining, reset_ts_seconds).
    Side effect: records the request even if allowed=False (counts replay).
    """
    now_ms = int(time.time() * 1000)
    window_ms = window_seconds * 1000
    key = f"ratelimit:{subject}:{endpoint}"
    member = str(uuid.uuid4())
    reset_ts = int(time.time()) + window_seconds

    pipe = redis.pipeline()
    # Remove entries outside the sliding window
    pipe.zremrangebyscore(key, 0, now_ms - window_ms)
    # Add this request
    pipe.zadd(key, {member: now_ms})
    # Count current window
    pipe.zcard(key)
    # Set expiry
    pipe.expire(key, window_seconds + 1)
    results = await pipe.execute()

    count = results[2]
    remaining = max(0, limit - count)
    allowed = count <= limit
    return allowed, remaining, reset_ts


# ── FastAPI middleware helper ─────────────────────────────────────────────────

async def enforce_rate_limit(
    request: Request,
    response: Response,
    tier: str = "beta",
    endpoint: str = "global",
    subject: str | None = None,
) -> None:
    """Call inside route handlers to enforce rate limits. Raises 429 if exceeded.

    Pass `subject=claims.sub` explicitly to key by user_id rather than IP.
    """
    redis: aioredis.Redis = request.app.state.redis
    limit = get_rpm_limit(tier)

    # Use explicit subject, then fallback to IP
    if subject is None:
        subject = getattr(request.state, "user_id", None) or _client_ip(request)

    allowed, remaining, reset_ts = await check_rate_limit(subject, endpoint, limit, redis)

    # Always add headers
    response.headers["X-RateLimit-Limit"] = str(limit)
    response.headers["X-RateLimit-Remaining"] = str(remaining)
    response.headers["X-RateLimit-Reset"] = str(reset_ts)

    if not allowed:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=f"Rate limit exceeded ({limit} req/min for {tier} tier)",
            headers={
                "X-RateLimit-Limit": str(limit),
                "X-RateLimit-Remaining": "0",
                "X-RateLimit-Reset": str(reset_ts),
                "Retry-After": str(reset_ts - int(time.time())),
            },
        )


def _client_ip(request: Request) -> str:
    forwarded = request.headers.get("X-Forwarded-For")
    if forwarded:
        return forwarded.split(",")[0].strip()
    return request.client.host if request.client else "unknown"
