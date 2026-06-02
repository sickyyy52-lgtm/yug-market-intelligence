"""Password-based login flow tests."""
from __future__ import annotations

import json

import pytest


_PW = "TestPass123"
_EMAIL = "alice@arthaura.in"


async def _signup_and_verify(client, fake_redis, email=_EMAIL, password=_PW):
    """Helper: sign up and receive tokens immediately."""
    r = await client.post(
        "/api/v1/auth/signup",
        json={
            "full_name": "Alice Analyst",
            "email": email,
            "phone_number": "+91 98765 43210",
            "password": password,
        },
    )
    assert r.status_code == 200
    return r.json()


# ── Login ─────────────────────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_login_with_correct_password_returns_tokens(client, fake_redis):
    await _signup_and_verify(client, fake_redis)
    r = await client.post(
        "/api/v1/auth/login",
        json={"email": _EMAIL, "password": _PW},
    )
    assert r.status_code == 200
    body = r.json()
    assert "access_token" in body
    assert "refresh_token" in body
    assert body["token_type"] == "bearer"


@pytest.mark.asyncio
async def test_login_with_wrong_password_returns_401(client, fake_redis):
    await _signup_and_verify(client, fake_redis)
    r = await client.post(
        "/api/v1/auth/login",
        json={"email": _EMAIL, "password": "WrongPass123"},
    )
    assert r.status_code == 401
    assert r.json()["detail"] == "Invalid credentials"


@pytest.mark.asyncio
async def test_login_unknown_email_returns_401(client):
    r = await client.post(
        "/api/v1/auth/login",
        json={"email": "nobody@nowhere.com", "password": "AnyPass123"},
    )
    assert r.status_code == 401
    assert r.json()["detail"] == "Invalid credentials"


@pytest.mark.asyncio
async def test_login_allows_legacy_unverified_user_and_returns_tokens(client, fake_redis):
    """Legacy unverified users should still authenticate successfully."""
    from services.yug_api.auth.passwords import hash_password
    from services.yug_api.user_store import create_user

    email = "unverified@arthaura.in"
    await create_user(
        email=email,
        password_hash=hash_password(_PW),
        redis=fake_redis,
        email_verified=False,
    )
    r = await client.post(
        "/api/v1/auth/login",
        json={"email": email, "password": _PW},
    )
    assert r.status_code == 200
    assert "access_token" in r.json()


@pytest.mark.asyncio
async def test_login_wrong_password_never_hard_blocks_and_resets_on_success(client, fake_redis):
    await _signup_and_verify(client, fake_redis)
    key = f"auth:login_fail:{_EMAIL}"

    for _ in range(12):
        r = await client.post(
            "/api/v1/auth/login",
            json={"email": _EMAIL, "password": "WrongPass123"},
        )
        assert r.status_code == 401

    failures = await fake_redis.hget(key, "failures")
    assert int(failures) == 12

    success = await client.post(
        "/api/v1/auth/login",
        json={"email": _EMAIL, "password": _PW},
    )
    assert success.status_code == 200
    assert await fake_redis.exists(key) == 0

    next_failure = await client.post(
        "/api/v1/auth/login",
        json={"email": _EMAIL, "password": "WrongPass123"},
    )
    assert next_failure.status_code == 401
    failures = await fake_redis.hget(key, "failures")
    assert int(failures) == 1


@pytest.mark.asyncio
async def test_signup_clears_existing_login_failure_state(client, fake_redis):
    email = "fresh@arthaura.in"
    key = f"auth:login_fail:{email}"
    await fake_redis.hset(
        key,
        mapping={"failures": "6", "last_failure_at": "123456.0"},
    )
    await fake_redis.expire(key, 900)

    response = await client.post(
        "/api/v1/auth/signup",
        json={"email": email, "password": _PW},
    )

    assert response.status_code == 200
    assert await fake_redis.exists(key) == 0


# ── Signup edge cases ────────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_signup_with_existing_verified_user_returns_409(client, fake_redis):
    """Existing accounts should be told to sign in instead of re-signing up."""
    await _signup_and_verify(client, fake_redis)
    r = await client.post(
        "/api/v1/auth/signup",
        json={"email": _EMAIL, "password": "OtherPass123"},
    )
    assert r.status_code == 409
    assert "sign in" in r.json()["detail"].lower()


@pytest.mark.asyncio
async def test_signup_weak_password_rejected(client):
    for pw in ["short", "alllowercase1", "ALLUPPERCASE1", "NoDigitsAtAll"]:
        r = await client.post(
            "/api/v1/auth/signup",
            json={"email": f"weak_{pw}@x.com", "password": pw},
        )
        assert r.status_code in (400, 422), f"Expected reject for {pw!r}, got {r.status_code}"


# ── Forgot / reset password ───────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_forgot_password_sends_otp(client, fake_redis):
    await _signup_and_verify(client, fake_redis)
    r = await client.post(
        "/api/v1/auth/forgot-password",
        json={"email": _EMAIL},
    )
    assert r.status_code == 202
    # OTP should be stored under reset namespace
    otp = await fake_redis.get(f"otp:reset:{_EMAIL}")
    assert otp is not None


@pytest.mark.asyncio
async def test_forgot_password_unknown_email_silent(client, fake_redis):
    """Unknown email returns 202 (same as success) — no enumeration."""
    r = await client.post(
        "/api/v1/auth/forgot-password",
        json={"email": "ghost@nowhere.com"},
    )
    assert r.status_code == 202
    # But no OTP should be issued
    otp = await fake_redis.get("otp:reset:ghost@nowhere.com")
    assert otp is None


@pytest.mark.asyncio
async def test_reset_password_completes_flow_and_logs_in(client, fake_redis):
    await _signup_and_verify(client, fake_redis)
    new_pw = "NewPass456"

    # Request reset
    r = await client.post(
        "/api/v1/auth/forgot-password",
        json={"email": _EMAIL},
    )
    assert r.status_code == 202
    otp = await fake_redis.get(f"otp:reset:{_EMAIL}")

    # Reset
    r = await client.post(
        "/api/v1/auth/reset-password",
        json={"email": _EMAIL, "otp": otp, "new_password": new_pw},
    )
    assert r.status_code == 200
    assert "access_token" in r.json()

    # Old password must no longer work
    r = await client.post(
        "/api/v1/auth/login",
        json={"email": _EMAIL, "password": _PW},
    )
    assert r.status_code == 401

    # New password works
    r = await client.post(
        "/api/v1/auth/login",
        json={"email": _EMAIL, "password": new_pw},
    )
    assert r.status_code == 200


@pytest.mark.asyncio
async def test_reset_password_wrong_otp_rejected(client, fake_redis):
    await _signup_and_verify(client, fake_redis)
    await client.post("/api/v1/auth/forgot-password", json={"email": _EMAIL})

    r = await client.post(
        "/api/v1/auth/reset-password",
        json={"email": _EMAIL, "otp": "000000", "new_password": "NewPass456"},
    )
    assert r.status_code == 401


@pytest.mark.asyncio
async def test_reset_password_weak_new_password_rejected(client, fake_redis):
    await _signup_and_verify(client, fake_redis)
    await client.post("/api/v1/auth/forgot-password", json={"email": _EMAIL})
    otp = await fake_redis.get(f"otp:reset:{_EMAIL}")

    r = await client.post(
        "/api/v1/auth/reset-password",
        json={"email": _EMAIL, "otp": otp, "new_password": "weak"},
    )
    assert r.status_code in (400, 422)


# ── OTP namespace isolation ───────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_signup_verify_route_stays_missing_even_with_reset_otp(client, fake_redis):
    """Removed signup-verify endpoint stays absent even if a reset OTP exists."""
    await _signup_and_verify(client, fake_redis)

    # Trigger a reset OTP
    await client.post("/api/v1/auth/forgot-password", json={"email": _EMAIL})
    reset_otp = await fake_redis.get(f"otp:reset:{_EMAIL}")
    assert reset_otp is not None

    # Try to use the reset OTP on the legacy signup-verify endpoint.
    r = await client.post(
        "/api/v1/auth/signup/verify",
        json={"email": _EMAIL, "otp": reset_otp},
    )
    assert r.status_code == 404


# ── Password hashing primitives ──────────────────────────────────────────────

def test_hash_password_produces_different_hashes_for_same_plain():
    """Salt randomisation: same input → different hashes."""
    from services.yug_api.auth.passwords import hash_password
    h1 = hash_password(_PW)
    h2 = hash_password(_PW)
    assert h1 != h2


def test_verify_password_constant_truth_table():
    from services.yug_api.auth.passwords import hash_password, verify_password
    h = hash_password(_PW)
    assert verify_password(_PW, h) is True
    assert verify_password(_PW + "x", h) is False
    assert verify_password("", h) is False
    assert verify_password(_PW, "not-a-hash") is False


def test_is_strong_rules():
    from services.yug_api.auth.passwords import is_strong
    assert is_strong("TestPass123")[0] is True
    assert is_strong("short")[0] is False        # too short
    assert is_strong("alllower123")[0] is False  # no upper
    assert is_strong("ALLUPPER123")[0] is False  # no lower
    assert is_strong("NoDigitsHere")[0] is False  # no digit


@pytest.mark.asyncio
async def test_login_accepts_legacy_user_record_shape(client, fake_redis):
    from services.yug_api.auth.jwt import verify_access_token
    from services.yug_api.auth.passwords import hash_password

    legacy_user_id = "legacy-admin-id"
    await fake_redis.set("user_email:adityashelar1206@gmail.com", legacy_user_id)
    await fake_redis.set(
        f"user:{legacy_user_id}",
        json.dumps({
            "id": legacy_user_id,
            "email": "AdityaShelar1206@gmail.com",
            "hashed_password": hash_password("YugAdmin2026!"),
            "is_verified": True,
            "role": "ADMIN",
        }),
    )

    response = await client.post(
        "/api/v1/auth/login",
        json={"email": "adityashelar1206@gmail.com", "password": "YugAdmin2026!"},
    )

    assert response.status_code == 200
    claims = verify_access_token(response.json()["access_token"])
    assert claims.sub == legacy_user_id
    assert claims.role == "admin"
    assert "admin:write" in claims.scope


@pytest.mark.asyncio
async def test_ensure_admin_account_repairs_existing_admin_metadata(fake_redis):
    from services.yug_api.auth.passwords import hash_password
    from services.yug_api.user_store import ensure_admin_account, get_user_by_email, is_email_verified

    legacy_user_id = "legacy-existing-admin"
    await fake_redis.set("user_email:adityashelar1206@gmail.com", legacy_user_id)
    await fake_redis.set(
        f"user:{legacy_user_id}",
        json.dumps({
            "id": legacy_user_id,
            "email": "adityashelar1206@gmail.com",
            "hashed_password": hash_password("YugAdmin2026!"),
            "role": "ADMIN",
            "scope": ["signal:read"],
        }),
    )

    user = await ensure_admin_account(
        email="adityashelar1206@gmail.com",
        password="YugAdmin2026!",
        redis=fake_redis,
    )

    assert user.email == "adityashelar1206@gmail.com"
    assert user.tier == "institutional"
    assert "admin:write" in user.scope
    assert await is_email_verified(user.email, fake_redis) is True

    reloaded = await get_user_by_email(user.email, fake_redis)
    assert reloaded is not None
    assert reloaded.user_id == legacy_user_id


@pytest.mark.asyncio
async def test_login_repairs_stale_email_index_and_succeeds(client, fake_redis):
    from services.yug_api.auth.passwords import hash_password

    bogus_user_id = "bogus-user-id"
    actual_user_id = "actual-admin-id"
    await fake_redis.set("user_email:adityashelar1206@gmail.com", bogus_user_id)
    await fake_redis.set(
        f"user:{bogus_user_id}",
        json.dumps({
            "user_id": bogus_user_id,
            "email": "someoneelse@example.com",
            "password_hash": hash_password("OtherPass123"),
            "email_verified": True,
            "role": "user",
        }),
    )
    await fake_redis.set(
        f"user:{actual_user_id}",
        json.dumps({
            "id": actual_user_id,
            "email": "AdityaShelar1206@gmail.com",
            "hashed_password": hash_password("YugAdmin2026!"),
            "is_verified": True,
            "role": "ADMIN",
        }),
    )

    response = await client.post(
        "/api/v1/auth/login",
        json={"email": "adityashelar1206@gmail.com", "password": "YugAdmin2026!"},
    )

    assert response.status_code == 200
    assert await fake_redis.get("user_email:adityashelar1206@gmail.com") == actual_user_id


@pytest.mark.asyncio
async def test_login_with_invalid_password_hash_returns_409(client, fake_redis):
    user_id = "corrupted-password-user"
    await fake_redis.set("user_email:broken@arthaura.in", user_id)
    await fake_redis.set(
        f"user:{user_id}",
        json.dumps({
            "user_id": user_id,
            "email": "broken@arthaura.in",
            "password_hash": "not-a-valid-bcrypt-hash",
            "email_verified": True,
            "role": "user",
        }),
    )

    response = await client.post(
        "/api/v1/auth/login",
        json={"email": "broken@arthaura.in", "password": "AnyPass123"},
    )

    assert response.status_code == 409
    assert "corrupted" in response.json()["detail"].lower()
