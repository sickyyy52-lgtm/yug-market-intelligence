"""CP09 — Push REST endpoint tests."""
from __future__ import annotations

import pytest

from .conftest import _make_sub


@pytest.mark.asyncio
async def test_get_vapid_public_key(client):
    """VAPID public key endpoint requires no auth."""
    r = await client.get("/api/v1/push/vapid-public-key")
    assert r.status_code == 200
    data = r.json()
    assert "public_key" in data
    assert len(data["public_key"]) > 20   # base64url-encoded P-256 key


@pytest.mark.asyncio
async def test_subscribe_requires_auth(client):
    r = await client.post("/api/v1/push/subscribe", json={
        "endpoint": "https://push.example.com/x",
        "keys": {"p256dh": "AAA", "auth": "BBB"},
    })
    assert r.status_code == 401


@pytest.mark.asyncio
async def test_subscribe_success(client, auth_headers, app):
    sub = _make_sub()
    r = await client.post("/api/v1/push/subscribe", json={
        "endpoint": sub["endpoint"],
        "keys": sub["keys"],
    }, headers=auth_headers)
    assert r.status_code == 201
    data = r.json()
    assert data["status"] == "subscribed"
    assert data["subscription_count"] == 1


@pytest.mark.asyncio
async def test_subscribe_idempotent(client, auth_headers):
    """Re-subscribing the same endpoint should update, not duplicate."""
    sub = _make_sub("https://push.example.com/idempotent")
    payload = {"endpoint": sub["endpoint"], "keys": sub["keys"]}
    r1 = await client.post("/api/v1/push/subscribe", json=payload, headers=auth_headers)
    r2 = await client.post("/api/v1/push/subscribe", json=payload, headers=auth_headers)
    assert r1.status_code == 201
    assert r2.status_code == 201
    # Count should still be 1 (deduplicated)
    assert r2.json()["subscription_count"] == 1


@pytest.mark.asyncio
async def test_unsubscribe_success(client, auth_headers):
    sub = _make_sub("https://push.example.com/unsub-me")
    await client.post("/api/v1/push/subscribe", json={
        "endpoint": sub["endpoint"], "keys": sub["keys"],
    }, headers=auth_headers)
    r = await client.request(
        "DELETE", "/api/v1/push/subscribe",
        json={"endpoint": sub["endpoint"]},
        headers=auth_headers,
    )
    assert r.status_code == 200
    assert r.json()["status"] == "unsubscribed"


@pytest.mark.asyncio
async def test_unsubscribe_not_found(client, auth_headers):
    r = await client.request(
        "DELETE", "/api/v1/push/subscribe",
        json={"endpoint": "https://push.example.com/ghost"},
        headers=auth_headers,
    )
    assert r.status_code == 404


@pytest.mark.asyncio
async def test_test_push_no_subscriptions(client, auth_headers):
    r = await client.post("/api/v1/push/test", headers=auth_headers)
    assert r.status_code == 404
