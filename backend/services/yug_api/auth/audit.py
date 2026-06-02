"""Structured auth event audit log.

All authentication events are logged as structured JSON records.
In production these are shipped to CloudWatch / a SIEM.

Log format (structlog / stdlib JSON):
  {
    "event": "otp_requested",
    "email": "user@example.com",
    "ip": "1.2.3.4",
    "success": true,
    "timestamp": "2026-05-10T08:30:00Z"
  }

Events:
  otp_requested   — OTP email requested
  otp_verified    — OTP verify attempt (success or fail)
  login           — Access + refresh token issued
  token_refreshed — Refresh token rotated
  logout          — Refresh token revoked, access JTI blocked
  oauth_login     — Google OAuth token issued
"""
from __future__ import annotations

import logging

log = logging.getLogger("yug.audit")


def _log(event: str, **kwargs) -> None:
    log.info(
        event,
        extra={"audit": True, **kwargs},
    )


def otp_requested(email: str, ip: str) -> None:
    _log("otp_requested", email=email, ip=ip)


def otp_verified(email: str, ip: str, success: bool) -> None:
    _log("otp_verified", email=email, ip=ip, success=success)


def login(email: str, user_id: str, ip: str, method: str = "otp") -> None:
    _log("login", email=email, user_id=user_id, ip=ip, method=method)


def token_refreshed(user_id: str, ip: str) -> None:
    _log("token_refreshed", user_id=user_id, ip=ip)


def logout(user_id: str, ip: str) -> None:
    _log("logout", user_id=user_id, ip=ip)


def oauth_login(email: str, user_id: str, ip: str, provider: str = "google") -> None:
    _log("oauth_login", email=email, user_id=user_id, ip=ip, provider=provider)


def auth_rejected(reason: str, ip: str, email: str = "") -> None:
    """Log a rejected auth attempt — brute force, blocked JTI, etc."""
    _log("auth_rejected", reason=reason, ip=ip, email=email)
