"""Auth routes: immediate signup, password login, and password-reset OTP.

Endpoints:
  POST /auth/signup            - register (email + password) -> tokens issued
  POST /auth/login             - password login -> tokens issued
  POST /auth/forgot-password   - start password reset -> OTP sent
  POST /auth/reset-password    - finish reset with OTP -> tokens issued
  POST /auth/refresh           - rotate refresh token
  POST /auth/logout            - invalidate session
  GET  /auth/google/login      - Google OAuth start
  GET  /auth/google/callback   - Google OAuth callback

OTP is now used only for password reset.
"""
from __future__ import annotations

import asyncio
import logging
import os
import secrets
import time

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import RedirectResponse
from redis.exceptions import RedisError

from ..analytics import track
from ..auth import audit
from ..auth.blocklist import block_jti
from ..auth.dependencies import get_current_user
from ..auth.jwt import ACCESS_TOKEN_TTL, JWTClaims, create_access_token
from ..auth.oauth import exchange_code, get_google_auth_url, get_google_userinfo, is_configured
from ..auth.otp import OTP_PURPOSE_RESET, issue_otp, otp_remaining_ttl, verify_otp
from ..auth.passwords import hash_password, is_strong, verify_password
from ..auth.refresh import create_refresh_token, revoke_refresh_token, rotate_refresh_token
from ..middleware.rate_limit import _client_ip, check_rate_limit
from ..schemas.auth import (
    ForgotPasswordBody,
    LoginBody,
    LogoutBody,
    RefreshBody,
    ResetPasswordBody,
    SignupBody,
    TokenResponse,
)
from ..user_store import (
    UserStoreAuthStateError,
    create_user,
    get_password_hash_by_user_id,
    get_user_by_email,
    touch_last_login,
    update_password_hash,
    upsert_user,
)

log = logging.getLogger(__name__)
router = APIRouter(prefix="/auth", tags=["auth"])

_OTP_IP_LIMIT = 5
_OTP_IP_WINDOW_SECONDS = 900
_ENVIRONMENT = os.getenv("ENVIRONMENT", "development").strip().lower()
_INVALID_CREDENTIALS_DETAIL = "Invalid credentials"
_LOGIN_BACKOFF_KEY_PREFIX = "auth:login_fail"
_LOGIN_BACKOFF_TTL_SECONDS = 900
_LOGIN_BACKOFF_START_AFTER = 3
_LOGIN_BACKOFF_INITIAL_SECONDS = 1.0
_LOGIN_BACKOFF_MAX_SECONDS = 8.0


def _normalise_email(email: str) -> str:
    return email.strip().lower()


def _auth_store_unavailable(detail: str = "Authentication service is temporarily unavailable. Please try again.") -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        detail=detail,
    )


def _login_backoff_key(email: str) -> str:
    return f"{_LOGIN_BACKOFF_KEY_PREFIX}:{email}"


def _soft_backoff_enabled() -> bool:
    return _ENVIRONMENT != "development"


async def _get_login_backoff_delay(email: str, redis) -> float:
    if not email or not _soft_backoff_enabled():
        return 0.0
    try:
        state = await redis.hgetall(_login_backoff_key(email))
    except (RedisError, OSError):
        log.warning(
            "AUTH_DEBUG login_backoff_bypass email=%s reason=redis_unavailable",
            email,
            exc_info=True,
        )
        return 0.0
    if not state:
        return 0.0
    try:
        failures = int(state.get("failures", 0) or 0)
        last_failure_at = float(state.get("last_failure_at", 0) or 0)
    except (TypeError, ValueError):
        return 0.0
    if failures < _LOGIN_BACKOFF_START_AFTER or last_failure_at <= 0:
        return 0.0

    cooldown_seconds = min(
        _LOGIN_BACKOFF_INITIAL_SECONDS * (2 ** (failures - _LOGIN_BACKOFF_START_AFTER)),
        _LOGIN_BACKOFF_MAX_SECONDS,
    )
    elapsed = max(0.0, time.time() - last_failure_at)
    return max(0.0, cooldown_seconds - elapsed)


async def _apply_login_backoff(email: str, redis) -> None:
    delay_seconds = await _get_login_backoff_delay(email, redis)
    if delay_seconds <= 0:
        return
    log.info("AUTH_DEBUG login_soft_backoff email=%s delay_s=%.2f", email, delay_seconds)
    await asyncio.sleep(delay_seconds)


async def _record_login_failure(email: str, redis) -> None:
    if not email:
        return
    try:
        key = _login_backoff_key(email)
        pipe = redis.pipeline()
        pipe.hincrby(key, "failures", 1)
        pipe.hset(key, mapping={"last_failure_at": f"{time.time():.6f}"})
        pipe.expire(key, _LOGIN_BACKOFF_TTL_SECONDS)
        await pipe.execute()
    except (RedisError, OSError):
        log.warning(
            "AUTH_DEBUG login_failure_state_skip email=%s reason=redis_unavailable",
            email,
            exc_info=True,
        )


async def _clear_login_failures(email: str, redis) -> None:
    if not email:
        return
    try:
        await redis.delete(_login_backoff_key(email))
    except (RedisError, OSError):
        log.warning(
            "AUTH_DEBUG login_failure_clear_skip email=%s reason=redis_unavailable",
            email,
            exc_info=True,
        )


async def _enforce_otp_ip_limit(request: Request) -> None:
    """Reject excessive OTP-related requests from a single IP."""
    ip = _client_ip(request)
    redis = request.app.state.redis
    try:
        allowed, _, reset_ts = await check_rate_limit(
            subject=f"otp_ip:{ip}",
            endpoint="otp",
            limit=_OTP_IP_LIMIT,
            redis=redis,
            window_seconds=_OTP_IP_WINDOW_SECONDS,
        )
    except (RedisError, OSError):
        log.exception("AUTH_DEBUG rate_limit_bypass endpoint=otp ip=%s reason=redis_unavailable", ip)
        return
    if not allowed:
        audit.auth_rejected("otp_ip_rate_limit", ip=ip)
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many OTP requests from this IP. Try again in 15 minutes.",
            headers={"Retry-After": str(reset_ts)},
        )


async def _issue_tokens(user, redis) -> TokenResponse:
    """Issue access + refresh tokens for an authenticated user."""
    log.info("AUTH_DEBUG token_issue_start user_id=%s email=%s", user.user_id, user.email)
    try:
        access_token = create_access_token(user.user_id, user.email, user.tier, user.scope)
        refresh = await create_refresh_token(user.user_id, user.email, user.tier, user.scope, redis)
    except (RedisError, OSError):
        log.exception(
            "AUTH_DEBUG token_issue_failed user_id=%s email=%s reason=redis_unavailable",
            user.user_id,
            user.email,
        )
        raise _auth_store_unavailable() from None
    except Exception:
        log.exception("AUTH_DEBUG token_issue_failed user_id=%s email=%s", user.user_id, user.email)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Unable to issue authentication tokens.",
        ) from None
    log.info("AUTH_DEBUG token_issue_success user_id=%s email=%s", user.user_id, user.email)
    return TokenResponse(
        access_token=access_token,
        refresh_token=refresh,
        expires_in=ACCESS_TOKEN_TTL,
    )


@router.post("/signup", response_model=TokenResponse, summary="Create account (email + password)")
async def signup(body: SignupBody, request: Request):
    """Register a new user and issue tokens immediately."""
    redis = request.app.state.redis
    ip = _client_ip(request)
    email = _normalise_email(str(body.email))
    log.info("AUTH_DEBUG signup_start email=%s ip=%s", email, ip)

    ok, reason = is_strong(body.password)
    if not ok:
        raise HTTPException(status_code=400, detail=reason)

    try:
        user = await create_user(
            email=email,
            password_hash=hash_password(body.password),
            redis=redis,
            full_name=body.full_name,
            phone_number=body.phone_number,
        )
    except ValueError:
        audit.auth_rejected("signup_race", ip=ip, email=email)
        raise HTTPException(status_code=409, detail="Account already exists. Sign in instead.") from None
    except (RedisError, OSError):
        log.exception("AUTH_DEBUG signup_create_failed email=%s", email)
        raise _auth_store_unavailable("User store is temporarily unavailable. Please try again.") from None
    except Exception:
        log.exception("AUTH_DEBUG signup_create_failed email=%s", email)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Unable to create account.",
        ) from None

    log.info("AUTH_DEBUG signup_user_created email=%s user_id=%s", email, user.user_id)
    try:
        await _clear_login_failures(email, redis)
        await touch_last_login(user.user_id, redis)
    except (RedisError, OSError):
        log.exception("AUTH_DEBUG signup_touch_last_login_failed email=%s user_id=%s", email, user.user_id)
        raise _auth_store_unavailable() from None
    audit.login(email=email, user_id=user.user_id, ip=ip, method="signup")
    await track("signup", user.user_id, redis)
    await track("login", user.user_id, redis)
    return await _issue_tokens(user, redis)


@router.post("/login", response_model=TokenResponse, summary="Password login")
async def login(body: LoginBody, request: Request):
    redis = request.app.state.redis
    ip = _client_ip(request)
    email = _normalise_email(str(body.email))
    redis_index_key = f"user_email:{email}"
    log.info("AUTH_DEBUG login_start email=%s ip=%s", email, ip)

    await _apply_login_backoff(email, redis)

    try:
        user = await get_user_by_email(email, redis)
    except (RedisError, OSError):
        log.exception("AUTH_DEBUG login_lookup_failed email=%s", email)
        raise _auth_store_unavailable() from None
    user_exists = user is not None
    user_key = f"user:{user.user_id}" if user else ""

    try:
        stored_hash = await get_password_hash_by_user_id(user.user_id, redis) if user else None
    except UserStoreAuthStateError as exc:
        verify_password(body.password, "$2b$12$" + "x" * 53)
        log.warning(
            "AUTH_DEBUG login_lookup email=%s user_exists=%s stored_hash_exists=%s auth_state_error=%s redis_index_key=%s user_key=%s",
            email,
            user_exists,
            False,
            exc.kind,
            redis_index_key,
            user_key,
        )
        audit.auth_rejected(exc.kind, ip=ip, email=email)
        detail = "Account password is not configured. Reset your password."
        if exc.kind == "invalid_password_hash":
            detail = "Account password is corrupted. Reset your password."
        raise HTTPException(status_code=409, detail=detail) from None
    except (RedisError, OSError):
        verify_password(body.password, "$2b$12$" + "x" * 53)
        log.exception("AUTH_DEBUG login_password_lookup_failed email=%s", email)
        raise _auth_store_unavailable() from None

    log.info(
        "AUTH_DEBUG login_lookup email=%s user_exists=%s stored_hash_exists=%s redis_index_key=%s user_key=%s",
        email,
        user_exists,
        bool(stored_hash),
        redis_index_key,
        user_key,
    )

    password_match = verify_password(body.password, stored_hash or "$2b$12$" + "x" * 53)
    log.info("AUTH_DEBUG password_check email=%s password_match=%s", email, password_match)
    if not user or not stored_hash or not password_match:
        if user and stored_hash and not password_match:
            await _record_login_failure(email, redis)
        audit_reason = "login_no_user" if not user else "login_bad_password"
        audit.auth_rejected(audit_reason, ip=ip, email=email)
        raise HTTPException(status_code=401, detail=_INVALID_CREDENTIALS_DETAIL)

    log.info(
        "AUTH_DEBUG verification_gate_source=none email=%s redis_index_key=%s user_key=%s",
        email,
        redis_index_key,
        user_key,
    )

    try:
        await _clear_login_failures(email, redis)
        await touch_last_login(user.user_id, redis)
    except (RedisError, OSError):
        log.exception("AUTH_DEBUG login_touch_last_login_failed email=%s user_id=%s", email, user.user_id)
        raise _auth_store_unavailable() from None
    audit.login(email=email, user_id=user.user_id, ip=ip, method="password")
    await track("login", user.user_id, redis)
    return await _issue_tokens(user, redis)


@router.post("/forgot-password", status_code=202, summary="Start password reset (sends OTP)")
async def forgot_password(body: ForgotPasswordBody, request: Request):
    await _enforce_otp_ip_limit(request)

    redis = request.app.state.redis
    ip = _client_ip(request)
    email = _normalise_email(str(body.email))

    user = await get_user_by_email(email, redis)
    if not user:
        audit.auth_rejected("reset_unknown_email", ip=ip, email=email)
        return {
            "message": "If your email is registered, a reset code has been sent.",
            "ttl_seconds": 600,
        }

    existing_ttl = await otp_remaining_ttl(email, redis, purpose=OTP_PURPOSE_RESET)
    if existing_ttl > 540:
        return {
            "message": "Reset code already sent. Please wait before requesting another.",
            "ttl_seconds": existing_ttl,
        }

    await issue_otp(email, redis, purpose=OTP_PURPOSE_RESET)
    audit.otp_requested(email=email, ip=ip)
    return {
        "message": "If your email is registered, a reset code has been sent.",
        "ttl_seconds": 600,
    }


@router.post("/reset-password", response_model=TokenResponse, summary="Finish password reset (OTP + new password)")
async def reset_password(body: ResetPasswordBody, request: Request):
    redis = request.app.state.redis
    ip = _client_ip(request)
    email = _normalise_email(str(body.email))

    ok_strong, reason = is_strong(body.new_password)
    if not ok_strong:
        raise HTTPException(status_code=400, detail=reason)

    valid = await verify_otp(email, body.otp, redis, purpose=OTP_PURPOSE_RESET)
    audit.otp_verified(email=email, ip=ip, success=valid)
    if not valid:
        raise HTTPException(status_code=401, detail="Invalid or expired reset code.")

    user = await get_user_by_email(email, redis)
    if not user:
        raise HTTPException(status_code=404, detail="Account not found.")

    await update_password_hash(email, hash_password(body.new_password), redis)
    await _clear_login_failures(email, redis)
    await touch_last_login(user.user_id, redis)

    audit.login(email=email, user_id=user.user_id, ip=ip, method="password_reset")
    await track("login", user.user_id, redis)
    return await _issue_tokens(user, redis)


@router.get("/google/login")
async def google_login(request: Request):
    if not is_configured():
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Google OAuth not configured on this server",
        )
    state = secrets.token_urlsafe(16)
    await request.app.state.redis.setex(f"oauth_state:{state}", 30, "1")
    return RedirectResponse(url=get_google_auth_url(state=state))


@router.get("/google/callback")
async def google_callback(request: Request, code: str, state: str = ""):
    redis = request.app.state.redis
    ip = _client_ip(request)

    if state:
        valid_state = await redis.getdel(f"oauth_state:{state}")
        if not valid_state:
            raise HTTPException(status_code=400, detail="Invalid OAuth state")

    try:
        token_data = await exchange_code(code)
        userinfo = await get_google_userinfo(token_data["access_token"])
    except Exception as exc:
        log.exception("Google OAuth exchange failed")
        raise HTTPException(status_code=502, detail="Google OAuth failed") from exc

    email = _normalise_email(userinfo.get("email", ""))
    if not email:
        raise HTTPException(status_code=400, detail="Email not returned by Google")

    try:
        user = await upsert_user(email, redis)
    except (RedisError, OSError):
        log.exception("AUTH_DEBUG oauth_upsert_failed email=%s provider=google", email)
        raise _auth_store_unavailable() from None
    audit.oauth_login(email=email, user_id=user.user_id, ip=ip, provider="google")
    await track("login", user.user_id, redis)
    return await _issue_tokens(user, redis)


@router.post("/refresh", response_model=TokenResponse)
async def refresh_tokens(body: RefreshBody, request: Request):
    redis = request.app.state.redis
    ip = _client_ip(request)
    try:
        payload, new_refresh = await rotate_refresh_token(body.refresh_token, redis)
    except (RedisError, OSError):
        log.exception("AUTH_DEBUG refresh_failed reason=redis_unavailable ip=%s", ip)
        raise _auth_store_unavailable() from None
    if payload is None:
        raise HTTPException(
            status_code=401,
            detail="Refresh token invalid, expired, or already used",
        )
    access_token = create_access_token(
        payload["user_id"], payload["email"], payload["tier"], payload["scope"],
    )
    audit.token_refreshed(user_id=payload["user_id"], ip=ip)
    return TokenResponse(
        access_token=access_token,
        refresh_token=new_refresh,
        expires_in=ACCESS_TOKEN_TTL,
    )


@router.post("/logout", status_code=204)
async def logout(
    body: LogoutBody,
    request: Request,
    claims: JWTClaims = Depends(get_current_user),
):
    redis = request.app.state.redis
    ip = _client_ip(request)
    try:
        await revoke_refresh_token(body.refresh_token, redis)
        if claims.jti:
            await block_jti(claims.jti, claims.exp, redis)
    except (RedisError, OSError):
        log.exception("AUTH_DEBUG logout_failed user_id=%s reason=redis_unavailable", claims.sub)
        raise _auth_store_unavailable() from None
    audit.logout(user_id=claims.sub, ip=ip)
