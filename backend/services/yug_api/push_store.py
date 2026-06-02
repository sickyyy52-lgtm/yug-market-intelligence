"""Redis-backed Web Push subscription store.

Schema
------
push_subs:{user_id}   →  Redis list of JSON-serialised PushSubscription objects
                          (one entry per browser/device)

A PushSubscription has the shape expected by pywebpush::
    {
        "endpoint": "https://fcm.googleapis.com/fcm/send/...",
        "keys": {"p256dh": "<base64url>", "auth": "<base64url>"}
    }

We de-duplicate by endpoint: re-registering the same endpoint overwrites
the existing entry rather than creating a duplicate.
"""
from __future__ import annotations

import json
import logging
from typing import Any

import redis.asyncio as aioredis

log = logging.getLogger(__name__)

_MAX_SUBS_PER_USER = 20          # cap per-user subscriptions
_TTL_SECONDS = 60 * 60 * 24 * 90  # 90-day TTL; refreshed on re-subscribe


class PushStore:
    def __init__(self, redis: aioredis.Redis) -> None:
        self._redis = redis

    @staticmethod
    def _key(user_id: str) -> str:
        return f"push_subs:{user_id}"

    async def add(self, user_id: str, subscription: dict[str, Any]) -> None:
        """Store or update a push subscription for a user.

        De-duplicates by endpoint: if the same endpoint already exists,
        replaces it in-place; otherwise appends.
        """
        key = self._key(user_id)
        endpoint = subscription.get("endpoint", "")
        if not endpoint:
            raise ValueError("subscription must have an endpoint")

        # Fetch existing
        existing_raw = await self._redis.lrange(key, 0, -1)
        existing = [json.loads(r) for r in existing_raw]

        # Replace if endpoint already exists
        for i, sub in enumerate(existing):
            if sub.get("endpoint") == endpoint:
                existing[i] = subscription
                # Rebuild the list atomically
                pipe = self._redis.pipeline()
                pipe.delete(key)
                for s in existing:
                    pipe.rpush(key, json.dumps(s))
                pipe.expire(key, _TTL_SECONDS)
                await pipe.execute()
                log.debug("push_store: updated sub for user=%s", user_id)
                return

        # New subscription — enforce cap
        if len(existing) >= _MAX_SUBS_PER_USER:
            # Drop oldest
            await self._redis.lpop(key)

        await self._redis.rpush(key, json.dumps(subscription))
        await self._redis.expire(key, _TTL_SECONDS)
        log.debug("push_store: added sub for user=%s", user_id)

    async def remove(self, user_id: str, endpoint: str) -> bool:
        """Remove a push subscription by endpoint. Returns True if found."""
        key = self._key(user_id)
        existing_raw = await self._redis.lrange(key, 0, -1)
        existing = [json.loads(r) for r in existing_raw]
        new_list = [s for s in existing if s.get("endpoint") != endpoint]
        if len(new_list) == len(existing):
            return False  # not found

        pipe = self._redis.pipeline()
        pipe.delete(key)
        for s in new_list:
            pipe.rpush(key, json.dumps(s))
        if new_list:
            pipe.expire(key, _TTL_SECONDS)
        await pipe.execute()
        log.debug("push_store: removed sub for user=%s", user_id)
        return True

    async def get_all(self, user_id: str) -> list[dict[str, Any]]:
        """Return all push subscriptions for a user."""
        key = self._key(user_id)
        raw = await self._redis.lrange(key, 0, -1)
        return [json.loads(r) for r in raw]

    async def get_all_users(self) -> list[str]:
        """Return all user_ids that have push subscriptions (scan-based)."""
        user_ids: list[str] = []
        async for key in self._redis.scan_iter("push_subs:*"):
            user_ids.append(key.removeprefix("push_subs:"))
        return user_ids

    async def get_all_subscriptions(self) -> list[dict[str, Any]]:
        """Return every push subscription across all users (for broadcast)."""
        all_subs: list[dict[str, Any]] = []
        async for key in self._redis.scan_iter("push_subs:*"):
            raw = await self._redis.lrange(key, 0, -1)
            for r in raw:
                all_subs.append(json.loads(r))
        return all_subs

    async def count(self, user_id: str) -> int:
        return await self._redis.llen(self._key(user_id))
