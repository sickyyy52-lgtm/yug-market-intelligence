"""
Dhan access-token store — Redis-backed, hot-swappable, TTL-aware.

CP6.5: Dhan tokens expire every 24h with no programmatic refresh.  This module
gives the system a single place to read the *current* token and lets admins
rotate it without redeploying.

Storage:
  Redis key                    Value                       TTL
  ─────────────────────────────────────────────────────────────────────────────
  dhan:access_token            opaque string                23 h
  dhan:token_set_at            unix epoch seconds (int)     23 h
  dhan:token_set_by            admin email                  23 h

The TTL is intentionally 23 h — one hour short of Dhan's stated 24 h — so the
system enters CP5's FEED_UNAVAILABLE state *before* upstream auth fails, rather
than silently sending stale credentials and getting a hard 401.

Public surface:
  configure(redis)             — wire to shared Redis at startup
  get_token()                  — current token (Redis → env var bootstrap fallback)
  set_token(token, set_by)     — admin rotation
  get_status()                 — diagnostics (set_at, set_by, ttl_remaining, source)
"""
from __future__ import annotations

import logging
import os
import time
from typing import Any

import redis.asyncio as aioredis

log = logging.getLogger(__name__)

_TOKEN_TTL_SEC = 23 * 3600  # 1 h shorter than Dhan's 24 h
_KEY_TOKEN = "dhan:access_token"
_KEY_SET_AT = "dhan:token_set_at"
_KEY_SET_BY = "dhan:token_set_by"


class DhanTokenStore:
    def __init__(self, redis: aioredis.Redis) -> None:
        self._redis = redis

    async def get_token(self) -> str | None:
        """Return the current token.

        Redis is the source of truth; the env var DHAN_ACCESS_TOKEN is used only
        as a bootstrap fallback for the very first connection after a fresh deploy.
        Returns None when no token is available anywhere (system enters
        FEED_UNAVAILABLE gracefully).
        """
        try:
            tok = await self._redis.get(_KEY_TOKEN)
            if tok:
                return tok
        except Exception:
            log.exception("dhan_token_store: Redis read failed; falling back to env")
        return os.getenv("DHAN_ACCESS_TOKEN") or None

    async def set_token(self, token: str, set_by: str = "system") -> None:
        """Atomically write a new token + audit fields.  TTL: 23 h."""
        token = token.strip()
        if not token:
            raise ValueError("dhan token must not be empty")
        now = int(time.time())
        # Pipeline so the three keys are written together and share their TTL
        pipe = self._redis.pipeline()
        pipe.setex(_KEY_TOKEN, _TOKEN_TTL_SEC, token)
        pipe.setex(_KEY_SET_AT, _TOKEN_TTL_SEC, str(now))
        pipe.setex(_KEY_SET_BY, _TOKEN_TTL_SEC, set_by)
        await pipe.execute()
        log.info("dhan_token_store: token rotated by %s (ttl=%ds)", set_by, _TOKEN_TTL_SEC)

    async def get_status(self) -> dict[str, Any]:
        """Return diagnostic info — safe to expose via admin endpoint.

        Never includes the token itself.
        """
        try:
            ttl = await self._redis.ttl(_KEY_TOKEN)
            set_at_raw = await self._redis.get(_KEY_SET_AT)
            set_by = await self._redis.get(_KEY_SET_BY)
        except Exception:
            log.exception("dhan_token_store: status read failed")
            ttl = -2
            set_at_raw = None
            set_by = None

        in_redis = ttl is not None and ttl > 0
        env_present = bool(os.getenv("DHAN_ACCESS_TOKEN"))

        if in_redis:
            source = "redis"
        elif env_present:
            source = "env_bootstrap"
        else:
            source = "missing"

        return {
            "source": source,
            "ttl_remaining_sec": max(0, ttl) if in_redis else 0,
            "set_at_ts": int(set_at_raw) if set_at_raw else None,
            "set_by": set_by,
            "env_fallback_available": env_present,
        }


# ─────────────────────────────────────────────────────────────────────────────
# Module singleton
# ─────────────────────────────────────────────────────────────────────────────
_INSTANCE: DhanTokenStore | None = None


def configure(redis: aioredis.Redis) -> None:
    global _INSTANCE
    _INSTANCE = DhanTokenStore(redis)


def get_store() -> DhanTokenStore | None:
    return _INSTANCE


async def get_token() -> str | None:
    """Convenience: read the current token without holding a DhanTokenStore."""
    if _INSTANCE is None:
        return os.getenv("DHAN_ACCESS_TOKEN") or None
    return await _INSTANCE.get_token()
