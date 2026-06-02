"""Sentry SDK initialisation for the Yug API.

Call `init_sentry()` once at application startup (before any other imports
that might throw). No-ops when SENTRY_DSN is not set.

Environment variables:
  SENTRY_DSN          — Sentry project DSN (required for capture)
  SENTRY_ENVIRONMENT  — defaults to ENVIRONMENT env var or 'development'
  SENTRY_TRACES_RATE  — float 0.0–1.0, defaults to 0.1 (10% tracing)
  SENTRY_RELEASE      — git SHA or semver tag, defaults to 'unknown'
"""
from __future__ import annotations

import logging
import os

log = logging.getLogger(__name__)


def init_sentry() -> None:
    """Initialise Sentry. Safe to call unconditionally — no-ops without DSN."""
    dsn = os.getenv("SENTRY_DSN", "")
    if not dsn:
        log.debug("Sentry DSN not set — error tracking disabled")
        return

    try:
        import sentry_sdk
        from sentry_sdk.integrations.fastapi import FastApiIntegration
        from sentry_sdk.integrations.starlette import StarletteIntegration
        from sentry_sdk.integrations.redis import RedisIntegration
        from sentry_sdk.integrations.logging import LoggingIntegration
    except ImportError:
        log.warning("sentry-sdk not installed — skipping Sentry init. pip install sentry-sdk[fastapi]")
        return

    environment = os.getenv("SENTRY_ENVIRONMENT", os.getenv("ENVIRONMENT", "development"))
    traces_rate = float(os.getenv("SENTRY_TRACES_RATE", "0.1"))
    release = os.getenv("SENTRY_RELEASE", "unknown")

    sentry_sdk.init(
        dsn=dsn,
        environment=environment,
        release=release,
        traces_sample_rate=traces_rate,
        integrations=[
            StarletteIntegration(transaction_style="url"),
            FastApiIntegration(transaction_style="url"),
            RedisIntegration(),
            LoggingIntegration(
                level=logging.INFO,       # capture INFO+ as breadcrumbs
                event_level=logging.ERROR,  # send ERROR+ as events
            ),
        ],
        # Never send PII to Sentry
        send_default_pii=False,
        # Strip sensitive request headers
        before_send=_before_send,
    )
    log.info(
        "Sentry initialised: env=%s release=%s traces=%.0f%%",
        environment, release, traces_rate * 100,
    )


def _before_send(event: dict, hint: dict) -> dict | None:  # type: ignore[type-arg]
    """Strip Authorization headers and OTP codes before sending to Sentry."""
    request = event.get("request", {})
    headers = request.get("headers", {})

    # Remove auth headers
    for key in list(headers.keys()):
        if key.lower() in ("authorization", "cookie", "x-api-key"):
            headers[key] = "[Filtered]"

    # Scrub OTP values from request body (they appear as plain JSON)
    data = request.get("data", "")
    if isinstance(data, str) and '"otp"' in data:
        import re
        data = re.sub(r'"otp"\s*:\s*"\d+"', '"otp": "[Filtered]"', data)
        request["data"] = data

    return event
