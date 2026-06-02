"""CP6.5 — DhanTokenStore unit tests."""
from __future__ import annotations

import pytest


@pytest.mark.asyncio
async def test_get_token_returns_none_when_unset(token_store, monkeypatch):
    monkeypatch.delenv("DHAN_ACCESS_TOKEN", raising=False)
    assert await token_store.get_token() is None


@pytest.mark.asyncio
async def test_get_token_falls_back_to_env_var(token_store, monkeypatch):
    monkeypatch.setenv("DHAN_ACCESS_TOKEN", "env-bootstrap-token")
    # No Redis token set; env fallback should win.
    assert await token_store.get_token() == "env-bootstrap-token"


@pytest.mark.asyncio
async def test_set_token_persists_to_redis(token_store, monkeypatch):
    monkeypatch.setenv("DHAN_ACCESS_TOKEN", "env-bootstrap-token")
    await token_store.set_token("fresh-redis-token", set_by="admin@yug.app")
    # Redis is primary — env var should NOT be returned when Redis has a value.
    assert await token_store.get_token() == "fresh-redis-token"


@pytest.mark.asyncio
async def test_set_token_rejects_empty(token_store):
    with pytest.raises(ValueError):
        await token_store.set_token("   ", set_by="admin")


@pytest.mark.asyncio
async def test_set_token_strips_whitespace(token_store):
    await token_store.set_token("  surrounded-by-spaces  ", set_by="admin")
    assert await token_store.get_token() == "surrounded-by-spaces"


@pytest.mark.asyncio
async def test_status_after_set_shows_redis_source(token_store):
    await token_store.set_token("real-jwt-token-data", set_by="admin@yug.app")
    status = await token_store.get_status()
    assert status["source"] == "redis"
    assert status["ttl_remaining_sec"] > 22 * 3600  # 23 h TTL minus tiny clock drift
    assert status["set_by"] == "admin@yug.app"
    assert status["set_at_ts"] is not None


@pytest.mark.asyncio
async def test_status_when_unset_with_env_fallback(token_store, monkeypatch):
    monkeypatch.setenv("DHAN_ACCESS_TOKEN", "env-bootstrap")
    status = await token_store.get_status()
    assert status["source"] == "env_bootstrap"
    assert status["env_fallback_available"] is True
    assert status["ttl_remaining_sec"] == 0


@pytest.mark.asyncio
async def test_status_when_completely_missing(token_store, monkeypatch):
    monkeypatch.delenv("DHAN_ACCESS_TOKEN", raising=False)
    status = await token_store.get_status()
    assert status["source"] == "missing"
    assert status["env_fallback_available"] is False


@pytest.mark.asyncio
async def test_status_never_returns_token_value(token_store):
    """Belt-and-suspenders: the status dict must never include the token itself."""
    await token_store.set_token("super-secret-jwt-payload", set_by="admin")
    status = await token_store.get_status()
    # No field should contain the token value
    for v in status.values():
        if isinstance(v, str):
            assert "super-secret-jwt-payload" not in v


@pytest.mark.asyncio
async def test_rotation_overwrites_previous_token(token_store):
    await token_store.set_token("first-token-value", set_by="admin")
    await token_store.set_token("second-token-value", set_by="admin")
    assert await token_store.get_token() == "second-token-value"
