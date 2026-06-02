"""CP10: Audit logging tests for auth flows."""
from __future__ import annotations

from unittest.mock import patch

import pytest


_PW = "TestPass123"


@pytest.mark.asyncio
async def test_signup_emits_login_audit_log(client, fake_redis):
    """Successful signup should emit a login audit event for the new session."""
    with patch("services.yug_api.routers.auth.audit") as mock_audit:
        response = await client.post(
            "/api/v1/auth/signup",
            json={"email": "audit_test@arthaura.in", "password": _PW},
            headers={"X-Forwarded-For": "192.168.1.50"},
        )
    assert response.status_code == 200
    mock_audit.login.assert_called_once()
    call_kwargs = mock_audit.login.call_args.kwargs
    assert call_kwargs["email"] == "audit_test@arthaura.in"
    assert call_kwargs["ip"] == "192.168.1.50"
    assert call_kwargs["method"] == "signup"


@pytest.mark.asyncio
async def test_failed_password_login_emits_rejected_event_without_hard_lockout(client, fake_redis):
    """Bad password attempts should emit auth_rejected but remain retryable."""
    await client.post(
        "/api/v1/auth/signup",
        json={"email": "audit_login@arthaura.in", "password": _PW},
    )

    with patch("services.yug_api.routers.auth.audit") as mock_audit:
        first = await client.post(
            "/api/v1/auth/login",
            json={"email": "audit_login@arthaura.in", "password": "WrongPass123"},
            headers={"X-Forwarded-For": "10.10.10.10"},
        )
        second = await client.post(
            "/api/v1/auth/login",
            json={"email": "audit_login@arthaura.in", "password": "WrongPass123"},
            headers={"X-Forwarded-For": "10.10.10.10"},
        )

    assert first.status_code == 401
    assert second.status_code == 401
    mock_audit.auth_rejected.assert_called()
    rejected_call = mock_audit.auth_rejected.call_args
    assert "login_bad_password" in str(rejected_call)


@pytest.mark.asyncio
async def test_logout_emits_audit_event(client, fake_redis):
    """Logout must emit logout audit event."""
    from services.yug_api.auth.jwt import create_access_token
    from services.yug_api.auth.refresh import create_refresh_token
    from services.yug_api.user_store import upsert_user

    user = await upsert_user("logout_audit@arthaura.in", fake_redis)
    access = create_access_token(user.user_id, user.email)
    refresh = await create_refresh_token(user.user_id, user.email, "beta", [], fake_redis)

    with patch("services.yug_api.routers.auth.audit") as mock_audit:
        response = await client.post(
            "/api/v1/auth/logout",
            json={"refresh_token": refresh},
            headers={"Authorization": f"Bearer {access}"},
        )
    assert response.status_code == 204
    mock_audit.logout.assert_called_once()
