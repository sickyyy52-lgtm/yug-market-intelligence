"""CP09 — PushStore unit tests."""
from __future__ import annotations

import pytest

from services.yug_api.push_store import PushStore


def _sub(endpoint: str = "https://push.example.com/abc") -> dict:
    return {
        "endpoint": endpoint,
        "keys": {"p256dh": "AAABBB", "auth": "CCCDDD"},
    }


@pytest.mark.asyncio
async def test_add_and_retrieve(fake_redis):
    store = PushStore(fake_redis)
    await store.add("user1", _sub("https://push.example.com/1"))
    subs = await store.get_all("user1")
    assert len(subs) == 1
    assert subs[0]["endpoint"] == "https://push.example.com/1"


@pytest.mark.asyncio
async def test_add_multiple_devices(fake_redis):
    store = PushStore(fake_redis)
    await store.add("user1", _sub("https://push.example.com/dev1"))
    await store.add("user1", _sub("https://push.example.com/dev2"))
    subs = await store.get_all("user1")
    assert len(subs) == 2


@pytest.mark.asyncio
async def test_deduplication_by_endpoint(fake_redis):
    store = PushStore(fake_redis)
    sub = _sub("https://push.example.com/same")
    await store.add("user1", sub)
    # Re-register the same endpoint with updated keys
    sub_updated = {"endpoint": sub["endpoint"], "keys": {"p256dh": "NEW", "auth": "NEW"}}
    await store.add("user1", sub_updated)
    subs = await store.get_all("user1")
    assert len(subs) == 1
    assert subs[0]["keys"]["p256dh"] == "NEW"


@pytest.mark.asyncio
async def test_remove_subscription(fake_redis):
    store = PushStore(fake_redis)
    ep = "https://push.example.com/remove-me"
    await store.add("user1", _sub(ep))
    removed = await store.remove("user1", ep)
    assert removed is True
    subs = await store.get_all("user1")
    assert len(subs) == 0


@pytest.mark.asyncio
async def test_remove_nonexistent_returns_false(fake_redis):
    store = PushStore(fake_redis)
    removed = await store.remove("user1", "https://push.example.com/ghost")
    assert removed is False


@pytest.mark.asyncio
async def test_count(fake_redis):
    store = PushStore(fake_redis)
    assert await store.count("user1") == 0
    await store.add("user1", _sub("https://push.example.com/a"))
    assert await store.count("user1") == 1
    await store.add("user1", _sub("https://push.example.com/b"))
    assert await store.count("user1") == 2


@pytest.mark.asyncio
async def test_get_all_subscriptions_across_users(fake_redis):
    store = PushStore(fake_redis)
    await store.add("userA", _sub("https://push.example.com/a1"))
    await store.add("userA", _sub("https://push.example.com/a2"))
    await store.add("userB", _sub("https://push.example.com/b1"))
    all_subs = await store.get_all_subscriptions()
    assert len(all_subs) == 3


@pytest.mark.asyncio
async def test_get_all_users(fake_redis):
    store = PushStore(fake_redis)
    await store.add("userX", _sub("https://push.example.com/x"))
    await store.add("userY", _sub("https://push.example.com/y"))
    users = await store.get_all_users()
    assert set(users) >= {"userX", "userY"}


@pytest.mark.asyncio
async def test_add_requires_endpoint(fake_redis):
    store = PushStore(fake_redis)
    with pytest.raises(ValueError, match="endpoint"):
        await store.add("user1", {"keys": {"p256dh": "x", "auth": "y"}})
