"""Beta allowlist — invite-only access gate.

During the beta period, only pre-approved email addresses may sign in.
The allowlist is stored in Redis as a set:  beta_allowlist

Management:
  - Seed initial invitees via the CLI: scripts/ops/seed_allowlist.py
  - Add at runtime via POST /api/v1/admin/beta/invite (admin auth required)
  - The gate is bypassed when BETA_ALLOWLIST_ENABLED=false (dev default)

Redis key:  beta_allowlist  (no TTL — persists until manually cleared)
"""
from __future__ import annotations

import logging
import os

import redis.asyncio as aioredis

log = logging.getLogger(__name__)

_ALLOWLIST_KEY = "beta_allowlist"
_ENABLED = os.getenv("BETA_ALLOWLIST_ENABLED", "false").lower() == "true"


def is_allowlist_enabled() -> bool:
    """Returns True when the beta gate is active (BETA_ALLOWLIST_ENABLED=true)."""
    return _ENABLED


async def is_allowed(email: str, redis: aioredis.Redis) -> bool:
    """Return True if the email is on the allowlist (or gate is disabled)."""
    if not _ENABLED:
        return True
    result = await redis.sismember(_ALLOWLIST_KEY, email.lower())
    return bool(result)


async def add_to_allowlist(email: str, redis: aioredis.Redis) -> None:
    """Add an email to the beta allowlist."""
    await redis.sadd(_ALLOWLIST_KEY, email.lower())
    log.info("beta_allowlist: added %s", email)


async def remove_from_allowlist(email: str, redis: aioredis.Redis) -> None:
    """Remove an email from the beta allowlist."""
    await redis.srem(_ALLOWLIST_KEY, email.lower())
    log.info("beta_allowlist: removed %s", email)


async def list_allowlist(redis: aioredis.Redis) -> list[str]:
    """Return all emails currently on the allowlist."""
    members = await redis.smembers(_ALLOWLIST_KEY)
    return sorted(members)


async def allowlist_count(redis: aioredis.Redis) -> int:
    """Return number of invitees on the allowlist."""
    return await redis.scard(_ALLOWLIST_KEY)
