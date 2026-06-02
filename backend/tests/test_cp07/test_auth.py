"""CP07 auth tests: immediate signup, JWT validation, refresh rotation, logout."""
from __future__ import annotations

import time

import pytest


_PW = "TestPass123"


@pytest.mark.asyncio
async def test_signup_returns_tokens_immediately(client):
    response = await client.post(
        "/api/v1/auth/signup",
        json={
            "full_name": "User Test",
            "email": "user@test.com",
            "phone_number": "+91 98765 43210",
            "password": _PW,
        },
    )
    assert response.status_code == 200
    body = response.json()
    assert "access_token" in body
    assert "refresh_token" in body
    assert body["token_type"] == "bearer"
    assert body["expires_in"] > 0


@pytest.mark.asyncio
async def test_signup_existing_user_returns_409(client):
    email = "existing@test.com"
    await client.post("/api/v1/auth/signup", json={"email": email, "password": _PW})
    response = await client.post(
        "/api/v1/auth/signup",
        json={"email": email, "password": "OtherPass123"},
    )
    assert response.status_code == 409
    assert "sign in" in response.json()["detail"].lower()


@pytest.mark.asyncio
async def test_signup_verify_route_is_removed(client):
    response = await client.post(
        "/api/v1/auth/signup/verify",
        json={"email": "verify@test.com", "otp": "123456"},
    )
    assert response.status_code == 404


@pytest.mark.asyncio
async def test_signup_marks_user_verified(client, fake_redis):
    from services.yug_api.user_store import is_email_verified

    email = "verified@test.com"
    response = await client.post(
        "/api/v1/auth/signup",
        json={"email": email, "password": _PW},
    )
    assert response.status_code == 200
    assert await is_email_verified(email, fake_redis) is True


@pytest.mark.asyncio
async def test_signup_persists_full_name_and_phone_number(client, fake_redis):
    from services.yug_api.user_store import get_user_by_email

    email = "profile_fields@test.com"
    response = await client.post(
        "/api/v1/auth/signup",
        json={
            "full_name": "Shreyash Kulkarni",
            "email": email,
            "phone_number": "+91 99887 76655",
            "password": _PW,
        },
    )

    assert response.status_code == 200
    user = await get_user_by_email(email, fake_redis)
    assert user is not None
    assert user.full_name == "Shreyash Kulkarni"
    assert user.phone_number == "+91 99887 76655"


@pytest.mark.asyncio
async def test_jwt_valid_token_grants_access(client, auth_headers):
    r = await client.get("/api/v1/user/me", headers=auth_headers)
    assert r.status_code == 200


@pytest.mark.asyncio
async def test_jwt_missing_token_returns_401(client):
    r = await client.get("/api/v1/user/me")
    assert r.status_code == 401


@pytest.mark.asyncio
async def test_jwt_malformed_token_returns_401(client):
    r = await client.get("/api/v1/user/me", headers={"Authorization": "Bearer not.a.jwt"})
    assert r.status_code == 401


@pytest.mark.asyncio
async def test_jwt_expired_token_returns_401(client, fake_redis):
    """Create a token with ttl=-1 (already expired)."""
    from services.yug_api.auth.jwt import create_access_token
    from services.yug_api.user_store import upsert_user

    user = await upsert_user("expired@test.com", fake_redis)
    token = create_access_token(user.user_id, user.email, ttl=-1)
    r = await client.get("/api/v1/user/me", headers={"Authorization": f"Bearer {token}"})
    assert r.status_code == 401


@pytest.mark.asyncio
async def test_jwt_tampered_signature_returns_401(client, auth_tokens):
    """Modify the payload and re-attach the original signature -> should fail RS256 verify."""
    token = auth_tokens["access_token"]
    parts = token.split(".")
    payload_b64 = parts[1]
    tampered = payload_b64[:-1] + ("A" if payload_b64[-1] != "A" else "B")
    bad_token = f"{parts[0]}.{tampered}.{parts[2]}"
    r = await client.get("/api/v1/user/me", headers={"Authorization": f"Bearer {bad_token}"})
    assert r.status_code == 401


@pytest.mark.asyncio
async def test_jwt_claims_correct(auth_tokens):
    """JWT payload contains expected claims."""
    from services.yug_api.auth.jwt import verify_access_token

    claims = verify_access_token(auth_tokens["access_token"])
    assert claims.email == "test@arthaura.in"
    assert claims.tier == "beta"
    assert "signal:read" in claims.scope
    assert claims.exp > int(time.time())


@pytest.mark.asyncio
async def test_refresh_issues_new_pair(client, auth_tokens):
    r = await client.post("/api/v1/auth/refresh", json={"refresh_token": auth_tokens["refresh_token"]})
    assert r.status_code == 200
    body = r.json()
    assert "access_token" in body
    assert "refresh_token" in body
    assert body["access_token"] != auth_tokens["access_token"]
    assert body["refresh_token"] != auth_tokens["refresh_token"]


@pytest.mark.asyncio
async def test_refresh_old_token_rejected(client, auth_tokens):
    """After rotation, the old refresh token must be invalid."""
    old_refresh = auth_tokens["refresh_token"]
    r1 = await client.post("/api/v1/auth/refresh", json={"refresh_token": old_refresh})
    assert r1.status_code == 200

    r2 = await client.post("/api/v1/auth/refresh", json={"refresh_token": old_refresh})
    assert r2.status_code == 401


@pytest.mark.asyncio
async def test_refresh_invalid_token_rejected(client):
    r = await client.post("/api/v1/auth/refresh", json={"refresh_token": "not-a-real-token"})
    assert r.status_code == 401


@pytest.mark.asyncio
async def test_logout_invalidates_refresh_token(client, auth_tokens, auth_headers):
    r = await client.post(
        "/api/v1/auth/logout",
        json={"refresh_token": auth_tokens["refresh_token"]},
        headers=auth_headers,
    )
    assert r.status_code == 204

    r2 = await client.post("/api/v1/auth/refresh", json={"refresh_token": auth_tokens["refresh_token"]})
    assert r2.status_code == 401


@pytest.mark.asyncio
async def test_logout_requires_auth(client, auth_tokens):
    r = await client.post(
        "/api/v1/auth/logout",
        json={"refresh_token": auth_tokens["refresh_token"]},
    )
    assert r.status_code == 401


@pytest.mark.asyncio
async def test_public_key_endpoint(client):
    r = await client.get("/auth/public-key")
    assert r.status_code == 200
    body = r.json()
    assert body["algorithm"] == "RS256"
    assert "BEGIN PUBLIC KEY" in body["public_key_pem"]
