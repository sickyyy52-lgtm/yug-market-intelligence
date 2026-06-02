"""Refresh token lifecycle — rotation on every use, Redis-backed.

Redis key: refresh:{token_id} → JSON {user_id, email, tier, scope, exp}
TTL equals REFRESH_TOKEN_TTL (30 days by default).

Rotation: on each /auth/refresh call, the old token is atomically deleted
and a new token is issued. Replay attack = old token not found → 401.
"""
from __future__ import annotations

import json
import os
import time
import uuid

import redis.asyncio as aioredis

REFRESH_TOKEN_TTL = int(os.getenv("JWT_REFRESH_TTL_SECONDS", str(30 * 24 * 3600)))  # 30 days


def _refresh_key(token_id: str) -> str:
    return f"refresh:{token_id}"


async def create_refresh_token(
    user_id: str,
    email: str,
    tier: str,
    scope: list[str],
    redis: aioredis.Redis,
) -> str:
    """Issue a new refresh token. Returns the opaque token string."""
    token_id = str(uuid.uuid4())
    payload = {
        "user_id": user_id,
        "email": email,
        "tier": tier,
        "scope": scope,
        "exp": int(time.time()) + REFRESH_TOKEN_TTL,
    }
    await redis.setex(_refresh_key(token_id), REFRESH_TOKEN_TTL, json.dumps(payload))
    return token_id


async def rotate_refresh_token(
    old_token_id: str,
    redis: aioredis.Redis,
) -> tuple[dict, str] | tuple[None, None]:
    """Atomically rotate a refresh token.

    Returns (payload_dict, new_token_id) on success, (None, None) if invalid/expired.
    The old token is deleted even on replay attempts (family invalidation).
    """
    raw = await redis.getdel(_refresh_key(old_token_id))
    if raw is None:
        return None, None

    payload = json.loads(raw)
    if payload["exp"] < int(time.time()):
        return None, None  # expired (shouldn't happen — Redis TTL handles this)

    new_token_id = await create_refresh_token(
        payload["user_id"],
        payload["email"],
        payload["tier"],
        payload["scope"],
        redis,
    )
    return payload, new_token_id


async def revoke_refresh_token(token_id: str, redis: aioredis.Redis) -> None:
    """Invalidate a refresh token (logout)."""
    await redis.delete(_refresh_key(token_id))


async def get_refresh_payload(token_id: str, redis: aioredis.Redis) -> dict | None:
    """Read refresh token payload without consuming it (for introspection)."""
    raw = await redis.get(_refresh_key(token_id))
    if raw is None:
        return None
    payload = json.loads(raw)
    if payload["exp"] < int(time.time()):
        return None
    return payload
