"""CP12: Beta allowlist tests."""
from __future__ import annotations

import pytest
from unittest.mock import AsyncMock, patch


@pytest.mark.asyncio
async def test_add_and_check_allowlist(fake_redis):
    from services.yug_api.auth.beta_allowlist import add_to_allowlist, is_allowed

    await add_to_allowlist("beta@arthaura.in", fake_redis)
    assert await is_allowed("beta@arthaura.in", fake_redis)


@pytest.mark.asyncio
async def test_not_allowed_when_not_on_list(fake_redis):
    from services.yug_api.auth.beta_allowlist import is_allowed
    import os

    with patch.dict(os.environ, {"BETA_ALLOWLIST_ENABLED": "true"}):
        # Reimport to pick up env var — patch the module-level _ENABLED
        import importlib
        import services.yug_api.auth.beta_allowlist as mod
        with patch.object(mod, "_ENABLED", True):
            assert not await mod.is_allowed("stranger@gmail.com", fake_redis)


@pytest.mark.asyncio
async def test_allowlist_disabled_allows_all(fake_redis):
    """When the gate is off, all emails pass."""
    import services.yug_api.auth.beta_allowlist as mod
    with patch.object(mod, "_ENABLED", False):
        assert await mod.is_allowed("anyone@anywhere.com", fake_redis)


@pytest.mark.asyncio
async def test_remove_from_allowlist(fake_redis):
    from services.yug_api.auth.beta_allowlist import (
        add_to_allowlist, remove_from_allowlist, is_allowed
    )
    import services.yug_api.auth.beta_allowlist as mod

    await add_to_allowlist("remove_me@arthaura.in", fake_redis)
    await remove_from_allowlist("remove_me@arthaura.in", fake_redis)
    with patch.object(mod, "_ENABLED", True):
        assert not await mod.is_allowed("remove_me@arthaura.in", fake_redis)


@pytest.mark.asyncio
async def test_list_and_count_allowlist(fake_redis):
    from services.yug_api.auth.beta_allowlist import (
        add_to_allowlist, list_allowlist, allowlist_count
    )

    await add_to_allowlist("a@arthaura.in", fake_redis)
    await add_to_allowlist("b@arthaura.in", fake_redis)
    assert await allowlist_count(fake_redis) == 2
    emails = await list_allowlist(fake_redis)
    assert "a@arthaura.in" in emails
    assert "b@arthaura.in" in emails


@pytest.mark.asyncio
async def test_otp_silently_ignores_non_invitees(client, fake_redis):
    """Non-invited users get a 202 (same as success) — no information leakage."""
    import services.yug_api.auth.beta_allowlist as mod
    with patch.object(mod, "_ENABLED", True):
        with patch("services.yug_api.routers.auth.is_allowed",
                   new=AsyncMock(return_value=False)):
            r = await client.post(
                "/api/v1/auth/signup",
                json={"email": "notinvited@gmail.com", "password": "TestPass123"},
            )
    assert r.status_code == 202
    # Response message must match the success branch — no leakage of allowlist status
    assert "ttl_seconds" in r.json()


@pytest.mark.asyncio
async def test_admin_invite_endpoint(client, admin_headers, fake_redis):
    """POST /admin/beta/invite adds email to allowlist."""
    r = await client.post(
        "/api/v1/admin/beta/invite",
        json={"email": "newbeta@arthaura.in"},
        headers=admin_headers,
    )
    assert r.status_code == 201

    from services.yug_api.auth.beta_allowlist import is_allowed
    import services.yug_api.auth.beta_allowlist as mod
    with patch.object(mod, "_ENABLED", True):
        assert await mod.is_allowed("newbeta@arthaura.in", fake_redis)


@pytest.mark.asyncio
async def test_admin_invite_requires_scope(client, fake_redis):
    """Non-admin JWT cannot access invite endpoint."""
    from services.yug_api.auth.jwt import create_access_token
    token = create_access_token("user1", "user@arthaura.in", tier="beta")
    r = await client.post(
        "/api/v1/admin/beta/invite",
        json={"email": "x@arthaura.in"},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert r.status_code == 403
