"""User routes — profile and preferences."""
from __future__ import annotations

import logging

from fastapi import APIRouter, Depends, HTTPException, Request
from redis.exceptions import RedisError

from ..admin_identity import is_admin_email
from ..auth.dependencies import JWTClaims, get_current_user
from ..schemas.user import UserPreferencesUpdate, UserProfile, UserProfileUpdate
from ..user_store import get_user_by_id, update_preferences, update_user_profile

router = APIRouter(prefix="/user", tags=["user"])
log = logging.getLogger(__name__)


@router.get("/me", response_model=UserProfile)
async def get_me(request: Request, claims: JWTClaims = Depends(get_current_user)):
    """Return current authenticated user profile (with is_admin flag)."""
    log.info("AUTH_DEBUG user_me_start user_id=%s email=%s", claims.sub, claims.email)
    try:
        user = await get_user_by_id(claims.sub, request.app.state.redis)
    except (RedisError, OSError):
        log.exception("AUTH_DEBUG user_me_failed user_id=%s reason=redis_unavailable", claims.sub)
        raise HTTPException(status_code=503, detail="User service is temporarily unavailable.") from None
    if not user:
        raise HTTPException(status_code=404, detail="User not found")
    # Stamp is_admin from the single-source-of-truth identity check
    user.is_admin = is_admin_email(user.email)
    log.info("AUTH_DEBUG user_me_success user_id=%s email=%s", user.user_id, user.email)
    return user


@router.patch("/me", response_model=UserProfile)
async def patch_me(
    body: UserProfileUpdate,
    request: Request,
    claims: JWTClaims = Depends(get_current_user),
):
    """Update current authenticated user profile."""
    updates = body.model_dump(exclude_unset=True)
    if not updates:
        raise HTTPException(status_code=400, detail="No profile fields provided")

    try:
        user = await update_user_profile(
            claims.sub,
            request.app.state.redis,
            full_name=updates.get("full_name"),
            phone_number=updates.get("phone_number"),
            email=updates.get("email"),
        )
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except (RedisError, OSError):
        log.exception("AUTH_DEBUG user_patch_failed user_id=%s reason=redis_unavailable", claims.sub)
        raise HTTPException(status_code=503, detail="User service is temporarily unavailable.") from None

    if not user:
        raise HTTPException(status_code=404, detail="User not found")
    user.is_admin = is_admin_email(user.email)
    return user


@router.patch("/preferences", response_model=UserProfile)
async def patch_preferences(
    body: UserPreferencesUpdate,
    request: Request,
    claims: JWTClaims = Depends(get_current_user),
):
    """Update user preferences (partial update — only provided fields change)."""
    updates = body.model_dump(exclude_none=True)
    if not updates:
        raise HTTPException(status_code=400, detail="No preference fields provided")

    try:
        user = await update_preferences(claims.sub, updates, request.app.state.redis)
    except (RedisError, OSError):
        log.exception("AUTH_DEBUG user_preferences_failed user_id=%s reason=redis_unavailable", claims.sub)
        raise HTTPException(status_code=503, detail="User service is temporarily unavailable.") from None
    if not user:
        raise HTTPException(status_code=404, detail="User not found")
    return user
