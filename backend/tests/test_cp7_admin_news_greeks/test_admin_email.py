"""Admin-by-email tests."""
from __future__ import annotations

import pytest


def test_admin_identity_default_email():
    from services.yug_api.admin_identity import admin_email
    assert admin_email() == "adityashelar1206@gmail.com"


def test_admin_identity_default_password_strong():
    from services.yug_api.admin_identity import admin_default_password
    from services.yug_api.auth.passwords import is_strong
    ok, reason = is_strong(admin_default_password())
    assert ok, reason


def test_admin_identity_env_override(monkeypatch):
    from services.yug_api import admin_identity as ai
    monkeypatch.setenv("ADMIN_EMAIL", "Other@Example.COM ")
    assert ai.admin_email() == "other@example.com"


def test_is_admin_email_case_insensitive():
    from services.yug_api.admin_identity import is_admin_email
    assert is_admin_email("ADITYASHELAR1206@gmail.com") is True
    assert is_admin_email("adityashelar1206@gmail.com") is True
    assert is_admin_email("someone_else@gmail.com") is False
    assert is_admin_email(None) is False
    assert is_admin_email("") is False


@pytest.mark.asyncio
async def test_me_endpoint_marks_admin(client, admin_user_headers):
    resp = await client.get("/api/v1/user/me", headers=admin_user_headers)
    assert resp.status_code == 200
    assert resp.json()["is_admin"] is True


@pytest.mark.asyncio
async def test_me_endpoint_marks_normal_user_not_admin(client, normal_user_headers):
    resp = await client.get("/api/v1/user/me", headers=normal_user_headers)
    assert resp.status_code == 200
    assert resp.json()["is_admin"] is False


@pytest.mark.asyncio
async def test_admin_email_can_rotate_token_without_scope(client, admin_user_headers):
    """The admin email bypasses the admin:write scope requirement."""
    resp = await client.post(
        "/api/v1/admin/dhan/token",
        json={"token": "eyJ-real-looking-dhan-jwt-token"},
        headers=admin_user_headers,
    )
    assert resp.status_code == 200
    assert resp.json()["rotated"] is True


@pytest.mark.asyncio
async def test_normal_user_cannot_rotate_token(client, normal_user_headers):
    resp = await client.post(
        "/api/v1/admin/dhan/token",
        json={"token": "eyJ-real-looking-dhan-jwt-token"},
        headers=normal_user_headers,
    )
    assert resp.status_code == 403


@pytest.mark.asyncio
async def test_admin_email_can_read_token_status(client, admin_user_headers):
    resp = await client.get("/api/v1/admin/dhan/token/status", headers=admin_user_headers)
    assert resp.status_code == 200
