"""JWT access token blocklist — JTI-based revocation.

When a user logs out, their access token's JTI is added to a Redis set
with a TTL equal to the token's remaining lifetime.  Subsequent requests
carrying that token are rejected even before the 15-minute natural expiry.

Redis key: jwt_block:{jti}  →  "1"  (TTL = remaining token lifetime in seconds)
"""
from __future__ import annotations

import logging
import time

import redis.asyncio as aioredis

log = logging.getLogger(__name__)


async def block_jti(jti: str, exp: int, redis: aioredis.Redis) -> None:
    """Add a JTI to the blocklist. TTL is the token's remaining lifetime."""
    remaining = max(1, exp - int(time.time()))
    await redis.setex(f"jwt_block:{jti}", remaining, "1")
    log.info("auth: JTI blocked jti=%s ttl=%ds", jti, remaining)


async def is_jti_blocked(jti: str, redis: aioredis.Redis) -> bool:
    """Return True if the JTI has been revoked."""
    return bool(await redis.exists(f"jwt_block:{jti}"))
