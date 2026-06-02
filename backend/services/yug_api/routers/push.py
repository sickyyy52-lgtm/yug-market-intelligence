"""Push notification subscription endpoints.

GET  /push/vapid-public-key        — Public VAPID key (no auth required)
POST /push/subscribe               — Register a push subscription (JWT required)
DELETE /push/subscribe             — Remove a push subscription (JWT required)
POST /push/test                    — Send a test notification (JWT required, dev only)
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, HttpUrl

from ..auth.dependencies import JWTClaims, get_current_user
from ..push_sender import PUBLIC_KEY_B64, broadcast_push, daily_brief_payload

router = APIRouter(prefix="/push", tags=["push"])


# ── Schemas ───────────────────────────────────────────────────────────────────

class PushKeys(BaseModel):
    p256dh: str
    auth: str


class PushSubscriptionBody(BaseModel):
    endpoint: str
    keys: PushKeys


class UnsubscribeBody(BaseModel):
    endpoint: str


# ── Endpoints ─────────────────────────────────────────────────────────────────

@router.get("/vapid-public-key")
async def get_vapid_public_key():
    """Return the VAPID application server key for use with PushManager.subscribe()."""
    return {"public_key": PUBLIC_KEY_B64}


@router.post("/subscribe", status_code=status.HTTP_201_CREATED)
async def subscribe(
    body: PushSubscriptionBody,
    request: Request,
    claims: JWTClaims = Depends(get_current_user),
):
    """Save a browser push subscription for the authenticated user."""
    push_store = request.app.state.push_store
    subscription = {
        "endpoint": body.endpoint,
        "keys": {"p256dh": body.keys.p256dh, "auth": body.keys.auth},
    }
    await push_store.add(claims.sub, subscription)
    count = await push_store.count(claims.sub)
    return {"status": "subscribed", "subscription_count": count}


@router.delete("/subscribe", status_code=status.HTTP_200_OK)
async def unsubscribe(
    body: UnsubscribeBody,
    request: Request,
    claims: JWTClaims = Depends(get_current_user),
):
    """Remove a browser push subscription."""
    push_store = request.app.state.push_store
    removed = await push_store.remove(claims.sub, body.endpoint)
    if not removed:
        raise HTTPException(status_code=404, detail="Subscription not found")
    return {"status": "unsubscribed"}


@router.post("/test", status_code=status.HTTP_202_ACCEPTED)
async def send_test_push(
    request: Request,
    claims: JWTClaims = Depends(get_current_user),
):
    """Send a test push notification to all subscriptions for the current user.

    For development and verification only.
    """
    push_store = request.app.state.push_store
    subs = await push_store.get_all(claims.sub)
    if not subs:
        raise HTTPException(status_code=404, detail="No push subscriptions registered")

    payload = {
        "title": "Yug — Test Notification",
        "body": "Push notifications are working correctly.",
        "type": "test",
        "url": "/clarity",
    }
    sent, failed = await broadcast_push(subs, payload, ttl=60)
    return {"sent": sent, "failed": failed}
