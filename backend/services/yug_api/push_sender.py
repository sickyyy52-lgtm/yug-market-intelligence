"""VAPID Web Push sender.

Key loading order (mirrors jwt.py pattern):
  1. VAPID_PRIVATE_KEY env var (PEM string, \\n escaped)
  2. VAPID_PRIVATE_KEY_PATH env var (path to PEM file)
  3. Ephemeral P-256 key generated at startup (dev only — logged as WARNING)

The VAPID public key is always derived from the private key.

Push payload shape sent to the browser::

    {
        "title": "Yug — Market Update",
        "body": "NIFTY shifted from BULLISH to NEUTRAL",
        "type": "signal_change",     # | "daily_brief"
        "market_id": "NIFTY_INDEX",
        "url": "/clarity"
    }
"""
from __future__ import annotations

import asyncio
import base64
import json
import logging
import os
from typing import Any

from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
from py_vapid import Vapid
from pywebpush import WebPushException, webpush

log = logging.getLogger(__name__)

VAPID_SUBJECT = os.getenv("VAPID_SUBJECT", "mailto:push@arthaura.in")

_MARKET_LABELS = {
    "NIFTY_INDEX": "NIFTY",
    "BANKNIFTY_INDEX": "BANKNIFTY",
    "SENSEX_INDEX": "SENSEX",
}


# ── VAPID key loading ─────────────────────────────────────────────────────────

def _load_vapid() -> tuple[Vapid, str]:
    """Return (Vapid instance, url-safe base64 public key).

    Called once at module import. Uses environment variables or generates
    an ephemeral key pair for local development.
    """
    priv_pem_str: str | None = None

    # 1. Env var (PEM with escaped newlines)
    env_key = os.getenv("VAPID_PRIVATE_KEY", "")
    if env_key:
        priv_pem_str = env_key.replace("\\n", "\n")

    # 2. File path
    if not priv_pem_str:
        key_path = os.getenv("VAPID_PRIVATE_KEY_PATH", "")
        if key_path and os.path.exists(key_path):
            priv_pem_str = open(key_path).read()

    if priv_pem_str:
        vapid = Vapid.from_pem(priv_pem_str.encode())
    else:
        log.warning(
            "VAPID_PRIVATE_KEY not configured — generating ephemeral key. "
            "Push subscriptions will break on restart. Set VAPID_PRIVATE_KEY for production."
        )
        vapid = Vapid()
        vapid.generate_keys()

    # Derive URL-safe base64 public key (uncompressed point, no padding)
    raw = vapid.public_key.public_bytes(Encoding.X962, PublicFormat.UncompressedPoint)
    pub_b64 = base64.urlsafe_b64encode(raw).rstrip(b"=").decode()

    return vapid, pub_b64


_VAPID, PUBLIC_KEY_B64 = _load_vapid()


# ── Sending ───────────────────────────────────────────────────────────────────

async def send_push(
    subscription: dict[str, Any],
    payload: dict[str, Any],
    ttl: int = 86400,
) -> bool:
    """Send a single Web Push notification. Returns True on success.

    Runs the blocking `webpush()` call in a thread so it doesn't block
    the asyncio event loop.
    """
    def _send() -> bool:
        try:
            webpush(
                subscription_info=subscription,
                data=json.dumps(payload),
                vapid_private_key=_VAPID,
                vapid_claims={"sub": VAPID_SUBJECT},
                ttl=ttl,
            )
            return True
        except WebPushException as exc:
            # 410 Gone = subscription expired/revoked — caller should remove it
            if exc.response is not None and exc.response.status_code == 410:
                log.info("push: subscription gone (410), should be removed")
            else:
                log.warning("push: WebPushException: %s", exc)
            return False
        except Exception:
            log.exception("push: unexpected error sending notification")
            return False

    return await asyncio.to_thread(_send)


async def broadcast_push(
    subscriptions: list[dict[str, Any]],
    payload: dict[str, Any],
    ttl: int = 86400,
) -> tuple[int, int]:
    """Send push to a list of subscriptions concurrently.

    Returns (sent_count, failed_count).
    """
    if not subscriptions:
        return 0, 0

    results = await asyncio.gather(
        *[send_push(sub, payload, ttl) for sub in subscriptions],
        return_exceptions=True,
    )
    sent = sum(1 for r in results if r is True)
    failed = len(results) - sent
    log.info("push broadcast: sent=%d failed=%d", sent, failed)
    return sent, failed


# ── Payload builders ──────────────────────────────────────────────────────────

def signal_change_payload(
    market_id: str,
    old_state: str,
    new_state: str,
) -> dict[str, Any]:
    label = _MARKET_LABELS.get(market_id, market_id)
    return {
        "title": f"Yug — {label} Updated",
        "body": f"Read changed: {_state_label(old_state)} → {_state_label(new_state)}",
        "type": "signal_change",
        "market_id": market_id,
        "url": "/clarity",
    }


def daily_brief_payload() -> dict[str, Any]:
    return {
        "title": "Yug — Morning Brief",
        "body": "Today's market read is ready. 30 seconds to clarity.",
        "type": "daily_brief",
        "url": "/brief",
    }


def dhan_token_reminder_payload(hours_remaining: int) -> dict[str, Any]:
    """CP6.5: admin-only reminder to rotate the Dhan access token.

    Sent at 08:00 IST so the founder can rotate before the 09:15 IST market open.
    """
    return {
        "title": "Rotate Dhan token",
        "body": f"Token expires in ~{hours_remaining}h. Open Yug → Token.",
        "type": "dhan_token_reminder",
        "url": "/settings/dhan-token",
    }


def _state_label(state: str) -> str:
    return {
        "BULLISH": "Bullish",
        "BEARISH": "Bearish",
        "NEUTRAL": "Neutral",
        "STAND_ASIDE": "Stand Aside",
    }.get(state, state)
