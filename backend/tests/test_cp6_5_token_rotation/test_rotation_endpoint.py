"""CP6.5 — Admin rotation endpoint tests."""
from __future__ import annotations

from unittest.mock import AsyncMock

import pytest

_VALID_TOKEN = "eyJabcdefghijklmnopqrstuvwxyz.payload.signature"


# ── GET /admin/dhan/token/status ──────────────────────────────────────────────

@pytest.mark.asyncio
async def test_status_endpoint_requires_auth(client):
    resp = await client.get("/api/v1/admin/dhan/token/status")
    assert resp.status_code == 401


@pytest.mark.asyncio
async def test_status_endpoint_rejects_non_admin(client, non_admin_headers):
    resp = await client.get("/api/v1/admin/dhan/token/status", headers=non_admin_headers)
    assert resp.status_code == 403


@pytest.mark.asyncio
async def test_status_endpoint_returns_missing_when_unset(client, admin_headers, monkeypatch):
    monkeypatch.delenv("DHAN_ACCESS_TOKEN", raising=False)
    resp = await client.get("/api/v1/admin/dhan/token/status", headers=admin_headers)
    assert resp.status_code == 200
    body = resp.json()
    assert body["source"] == "missing"
    assert body["env_fallback_available"] is False


@pytest.mark.asyncio
async def test_status_endpoint_reports_env_fallback(client, admin_headers, monkeypatch):
    monkeypatch.setenv("DHAN_ACCESS_TOKEN", "bootstrap-token")
    resp = await client.get("/api/v1/admin/dhan/token/status", headers=admin_headers)
    assert resp.status_code == 200
    body = resp.json()
    assert body["source"] == "env_bootstrap"
    assert body["env_fallback_available"] is True


# ── POST /admin/dhan/token ────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_rotate_requires_auth(client):
    resp = await client.post("/api/v1/admin/dhan/token", json={"token": _VALID_TOKEN})
    assert resp.status_code == 401


@pytest.mark.asyncio
async def test_rotate_rejects_non_admin(client, non_admin_headers):
    resp = await client.post(
        "/api/v1/admin/dhan/token",
        json={"token": _VALID_TOKEN},
        headers=non_admin_headers,
    )
    assert resp.status_code == 403


@pytest.mark.asyncio
async def test_rotate_succeeds_with_valid_token(client, admin_headers, token_store):
    resp = await client.post(
        "/api/v1/admin/dhan/token",
        json={"token": _VALID_TOKEN},
        headers=admin_headers,
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["rotated"] is True
    assert body["reconnect_triggered"] is False  # no feed_consumer attached in test
    assert body["status"]["source"] == "redis"
    # Stored value should match what we sent
    assert await token_store.get_token() == _VALID_TOKEN


@pytest.mark.asyncio
async def test_rotate_rejects_empty_token(client, admin_headers):
    resp = await client.post(
        "/api/v1/admin/dhan/token",
        json={"token": "   "},
        headers=admin_headers,
    )
    assert resp.status_code == 400


@pytest.mark.asyncio
async def test_rotate_rejects_too_short_token(client, admin_headers):
    resp = await client.post(
        "/api/v1/admin/dhan/token",
        json={"token": "short"},
        headers=admin_headers,
    )
    assert resp.status_code == 400


@pytest.mark.asyncio
async def test_rotate_triggers_consumer_reconnect(client, admin_headers, app, token_store):
    """When a feed_consumer is attached to app.state, rotation calls its
    request_reconnect() method."""
    consumer = AsyncMock()
    app.state.feed_consumer = consumer

    resp = await client.post(
        "/api/v1/admin/dhan/token",
        json={"token": _VALID_TOKEN},
        headers=admin_headers,
    )
    assert resp.status_code == 200
    assert resp.json()["reconnect_triggered"] is True
    consumer.request_reconnect.assert_awaited_once()


@pytest.mark.asyncio
async def test_rotation_audit_records_admin_email(client, admin_headers, token_store):
    """The set_by field of the status should reflect the rotating admin's email."""
    await client.post(
        "/api/v1/admin/dhan/token",
        json={"token": _VALID_TOKEN},
        headers=admin_headers,
    )
    status = await token_store.get_status()
    assert status["set_by"] == "admin_cp6_5@arthaura.in"


@pytest.mark.asyncio
async def test_rotate_continues_if_consumer_reconnect_fails(client, admin_headers, app):
    """If consumer.request_reconnect() raises, rotation still succeeds — the new
    token is stored and the next natural reconnect attempt will pick it up."""
    consumer = AsyncMock()
    consumer.request_reconnect.side_effect = RuntimeError("WS already closed")
    app.state.feed_consumer = consumer

    resp = await client.post(
        "/api/v1/admin/dhan/token",
        json={"token": _VALID_TOKEN},
        headers=admin_headers,
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["rotated"] is True
    assert body["reconnect_triggered"] is False  # reconnect attempted but failed
