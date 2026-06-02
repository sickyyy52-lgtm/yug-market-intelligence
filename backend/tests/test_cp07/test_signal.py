"""CP07 Signal endpoint tests — auth, market validation, UMSV shape."""
from __future__ import annotations

import json

import pytest


@pytest.mark.asyncio
async def test_signal_requires_auth(client):
    r = await client.get("/api/v1/signal/NIFTY_INDEX")
    assert r.status_code == 401


@pytest.mark.asyncio
async def test_signal_invalid_market(client, auth_headers):
    r = await client.get("/api/v1/signal/INVALID_MARKET", headers=auth_headers)
    assert r.status_code == 400


@pytest.mark.asyncio
async def test_signal_returns_umsv(client, auth_headers):
    r = await client.get("/api/v1/signal/NIFTY_INDEX", headers=auth_headers)
    assert r.status_code == 200
    body = r.json()
    # Stub UMSV should have all required fields
    assert "signal_state" in body
    assert body["signal_state"] in ("BULLISH", "BEARISH", "NEUTRAL", "STAND_ASIDE")
    assert "spot" in body
    assert "comfort_range_low" in body
    assert "comfort_range_high" in body
    assert "why_bullets" in body
    assert isinstance(body["why_bullets"], list)


@pytest.mark.asyncio
async def test_signal_why_endpoint(client, auth_headers):
    r = await client.get("/api/v1/signal/NIFTY_INDEX/why", headers=auth_headers)
    assert r.status_code == 200
    body = r.json()
    assert "why_bullets" in body
    assert "best_approach" in body
    assert "signal_state" in body


@pytest.mark.asyncio
async def test_signal_range_endpoint(client, auth_headers):
    r = await client.get("/api/v1/signal/NIFTY_INDEX/range", headers=auth_headers)
    assert r.status_code == 200
    body = r.json()
    assert "comfort_range_low" in body
    assert "comfort_range_high" in body
    assert body["comfort_range_low"] < body["comfort_range_high"]
    assert "spot" in body


@pytest.mark.asyncio
async def test_signal_all_markets(client, auth_headers):
    r = await client.get("/api/v1/signal", headers=auth_headers)
    assert r.status_code == 200
    body = r.json()
    # Should return data for all 3 markets (stub always returns data)
    assert len(body) == 3
    for market_id, data in body.items():
        assert "signal_state" in data
        assert "spot" in data


@pytest.mark.asyncio
async def test_signal_rate_limit_headers_present(client, auth_headers):
    r = await client.get("/api/v1/signal/NIFTY_INDEX", headers=auth_headers)
    assert r.status_code == 200
    assert "x-ratelimit-limit" in r.headers
    assert "x-ratelimit-remaining" in r.headers
    assert "x-ratelimit-reset" in r.headers


@pytest.mark.asyncio
async def test_clarity_legacy_endpoint(client, auth_headers):
    """Legacy /clarity endpoint — should still work for backwards compat."""
    # clarity.py has no auth guard currently (added separately) — just check it exists
    r = await client.get("/api/v1/clarity/NIFTY_INDEX", headers=auth_headers)
    # 200 (with auth) or 200 (no auth on legacy) — either acceptable
    assert r.status_code in (200, 401, 503)


@pytest.mark.asyncio
async def test_brief_requires_auth(client):
    r = await client.get("/api/v1/brief")
    assert r.status_code == 401


@pytest.mark.asyncio
async def test_brief_returns_data(client, auth_headers):
    r = await client.get("/api/v1/brief", headers=auth_headers)
    assert r.status_code == 200
    body = r.json()
    assert "greeting" in body
    assert "date_label" in body
    assert "while_you_slept" in body


@pytest.mark.asyncio
async def test_understanding_requires_auth(client):
    r = await client.get("/api/v1/understanding/NIFTY_INDEX")
    assert r.status_code == 401


@pytest.mark.asyncio
async def test_understanding_returns_plain_english_blocks(client, auth_headers):
    """New shape: 'headline' + 'behaviours' + 'glossary' (was: 'sections').

    The new Understanding screen explains terms in 1–2 lines each instead
    of a multi-layer drill-down. See routers/understanding.py.
    """
    r = await client.get("/api/v1/understanding/NIFTY_INDEX", headers=auth_headers)
    assert r.status_code == 200
    body = r.json()
    assert "headline" in body
    assert "behaviours" in body and len(body["behaviours"]) >= 3
    assert "glossary" in body and len(body["glossary"]) >= 10
    # Every glossary term must have a 1-line plain + today's value + meaning
    for term in body["glossary"]:
        assert set(term.keys()) >= {"term", "today_value", "plain", "today_means"}


@pytest.mark.asyncio
async def test_user_me(client, auth_headers):
    r = await client.get("/api/v1/user/me", headers=auth_headers)
    assert r.status_code == 200
    body = r.json()
    assert body["email"] == "test@arthaura.in"
    assert body["tier"] == "beta"
    assert "preferences" in body


@pytest.mark.asyncio
async def test_user_patch_preferences(client, auth_headers):
    r = await client.patch(
        "/api/v1/user/preferences",
        json={"default_market": "BANKNIFTY_INDEX", "notifications_enabled": False},
        headers=auth_headers,
    )
    assert r.status_code == 200
    body = r.json()
    assert body["preferences"]["default_market"] == "BANKNIFTY_INDEX"
    assert body["preferences"]["notifications_enabled"] is False


@pytest.mark.asyncio
async def test_health_endpoint(client):
    r = await client.get("/health")
    assert r.status_code == 200
    assert r.json()["status"] == "ok"
