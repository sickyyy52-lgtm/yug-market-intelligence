"""FastAPI auth dependencies.

Usage:
  @router.get("/signal/{market_id}")
  async def get_signal(market: str, claims: JWTClaims = Depends(get_current_user)):
      ...
"""
from __future__ import annotations

from fastapi import Depends, HTTPException, Query, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from jose import JWTError
from redis.exceptions import RedisError

from . import audit
from .blocklist import is_jti_blocked
from .jwt import JWTClaims, verify_access_token

_bearer = HTTPBearer(auto_error=False)


def _extract_claims(token: str) -> JWTClaims:
    try:
        return verify_access_token(token)
    except JWTError as e:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=f"Invalid or expired token: {e}",
            headers={"WWW-Authenticate": "Bearer"},
        )


async def get_current_user(
    request: Request,
    creds: HTTPAuthorizationCredentials | None = Depends(_bearer),
) -> JWTClaims:
    """Require a valid Bearer JWT. Raises 401 if missing, invalid, or revoked."""
    if not creds:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authorization header required",
            headers={"WWW-Authenticate": "Bearer"},
        )

    claims = _extract_claims(creds.credentials)

    # Check JTI blocklist (logout revocation)
    if claims.jti:
        redis = getattr(getattr(request, "app", None), "state", None)
        redis = getattr(redis, "redis", None) if redis else None
        if redis:
            try:
                if await is_jti_blocked(claims.jti, redis):
                    ip = _get_ip(request)
                    audit.auth_rejected("jti_blocked", ip=ip, email=claims.email)
                    raise HTTPException(
                        status_code=status.HTTP_401_UNAUTHORIZED,
                        detail="Token has been revoked",
                        headers={"WWW-Authenticate": "Bearer"},
                    )
            except (RedisError, OSError):
                # Blocklist is secondary protection; auth should not 500 when Redis hiccups.
                pass

    return claims


async def optional_current_user(
    request: Request,
    creds: HTTPAuthorizationCredentials | None = Depends(_bearer),
) -> JWTClaims | None:
    """Return claims if JWT provided and valid, else None (unauthenticated allowed)."""
    if not creds:
        return None
    try:
        claims = verify_access_token(creds.credentials)
        if claims.jti:
            redis = getattr(getattr(request, "app", None), "state", None)
            redis = getattr(redis, "redis", None) if redis else None
            if redis:
                try:
                    if await is_jti_blocked(claims.jti, redis):
                        return None
                except (RedisError, OSError):
                    return claims
        return claims
    except JWTError:
        return None


async def ws_get_current_user(token: str = Query(..., description="JWT access token")) -> JWTClaims:
    """WebSocket auth — token passed as query param `?token=<jwt>`.

    Note: blocklist check is not performed here (WS upgrades bypass HTTP middleware).
    Revoked tokens are effectively locked out after natural expiry (max 15 min).
    """
    return _extract_claims(token)


def require_scope(required_scope: str):
    """Dependency factory: ensures the JWT has the required scope."""
    async def _check(claims: JWTClaims = Depends(get_current_user)) -> JWTClaims:
        if required_scope not in claims.scope:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Scope '{required_scope}' required",
            )
        return claims
    return _check


def _get_ip(request: Request) -> str:
    forwarded = request.headers.get("X-Forwarded-For")
    if forwarded:
        return forwarded.split(",")[0].strip()
    return request.client.host if request.client else "unknown"
