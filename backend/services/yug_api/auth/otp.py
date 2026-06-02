"""Password-reset OTP — generate, send via SendGrid, verify.

Purpose (namespace):
  reset   → password reset flow

Redis keys (per purpose):
  otp:{purpose}:{email}          → 6-digit code (TTL 600s)
  otp_attempts:{purpose}:{email} → remaining attempts counter (TTL 600s)

Email backend:
  OTP_EMAIL_BACKEND=sendgrid  → sends via SendGrid API (production)
  OTP_EMAIL_BACKEND=log       → prints to console with a big banner (dev default)

Required env vars for sendgrid backend:
  SENDGRID_API_KEY   — SendGrid API key
  OTP_FROM_EMAIL     — verified sender address (default: otp@arthaura.in)
  OTP_FROM_NAME      — sender display name (default: Yug by Arthaura)
"""
from __future__ import annotations

import asyncio
import logging
import os
import secrets

import redis.asyncio as aioredis

log = logging.getLogger(__name__)

# Valid purposes — anything else is rejected at the caller boundary
OTP_PURPOSE_RESET = "reset"
VALID_PURPOSES = {OTP_PURPOSE_RESET}

_OTP_TTL = 600          # 10 minutes
_MAX_ATTEMPTS = 3
_OTP_LENGTH = 6


def _otp_key(purpose: str, email: str) -> str:
    return f"otp:{purpose}:{email.lower()}"


def _attempts_key(purpose: str, email: str) -> str:
    return f"otp_attempts:{purpose}:{email.lower()}"


def _generate_otp() -> str:
    """Cryptographically random 6-digit OTP (no modulo bias)."""
    return str(secrets.randbelow(10 ** _OTP_LENGTH)).zfill(_OTP_LENGTH)


# ── SendGrid email templates ──────────────────────────────────────────────────

_RESET_SUBJECT = "Reset your Yug password"

_OTP_HTML_TEMPLATE = """\
<!DOCTYPE html>
<html>
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width,initial-scale=1">
  <title>{title}</title>
</head>
<body style="margin:0;padding:0;background:#FAFAF7;font-family:system-ui,sans-serif;">
  <table width="100%" cellpadding="0" cellspacing="0" style="background:#FAFAF7;padding:40px 0;">
    <tr><td align="center">
      <table width="480" cellpadding="0" cellspacing="0"
             style="background:#FFFFFF;border-radius:12px;padding:40px;
                    box-shadow:0 1px 4px rgba(0,0,0,.08);">
        <tr>
          <td style="padding-bottom:24px;border-bottom:1px solid #E8E8E4;">
            <span style="font-size:22px;font-weight:700;color:#1A1A18;letter-spacing:-0.5px;">
              Yug
            </span>
            <span style="font-size:13px;color:#8A8783;margin-left:8px;">by Arthaura</span>
          </td>
        </tr>
        <tr>
          <td style="padding-top:28px;">
            <p style="margin:0 0 8px;font-size:15px;color:#4A4A48;">
              {intro}
            </p>
            <div style="font-size:40px;font-weight:700;letter-spacing:8px;
                        color:#1A1A18;font-family:monospace;margin:16px 0 24px;">
              {otp_code}
            </div>
            <p style="margin:0 0 8px;font-size:13px;color:#8A8783;line-height:1.6;">
              This code expires in <strong>10 minutes</strong>. Do not share it with anyone.
            </p>
            <p style="margin:24px 0 0;font-size:13px;color:#8A8783;line-height:1.6;">
              If you didn&rsquo;t request this, you can safely ignore this email.
            </p>
          </td>
        </tr>
        <tr>
          <td style="padding-top:32px;border-top:1px solid #E8E8E4;margin-top:32px;">
            <p style="margin:0;font-size:12px;color:#B5B5B0;">
              Arthaura &middot; Market clarity for Indian derivatives traders
            </p>
          </td>
        </tr>
      </table>
    </td></tr>
  </table>
</body>
</html>
"""

_OTP_TEXT_TEMPLATE = """\
{intro}

  {otp_code}

This code expires in 10 minutes. Do not share it with anyone.

If you didn't request this, you can safely ignore this email.

— Yug by Arthaura
"""


def _render_email(purpose: str, code: str) -> tuple[str, str, str]:
    """Return (subject, html_body, text_body) for the given OTP purpose."""
    if purpose != OTP_PURPOSE_RESET:
        raise ValueError(f"Invalid OTP purpose: {purpose!r}. Allowed: {VALID_PURPOSES}")

    subject = _RESET_SUBJECT
    intro = "Use this code to reset your Yug password:"
    title = "Reset your password"

    html = _OTP_HTML_TEMPLATE.format(title=title, intro=intro, otp_code=code)
    text = _OTP_TEXT_TEMPLATE.format(intro=intro, otp_code=code)
    return subject, html, text


def _send_otp_sendgrid(to_email: str, purpose: str, code: str) -> None:
    """Synchronous SendGrid dispatch — called via asyncio.to_thread."""
    try:
        import sendgrid  # type: ignore[import]
        from sendgrid.helpers.mail import Mail  # type: ignore[import]
    except ImportError:
        log.error("sendgrid package not installed. pip install sendgrid")
        raise

    api_key = os.getenv("SENDGRID_API_KEY", "")
    from_email = os.getenv("OTP_FROM_EMAIL", "otp@arthaura.in")
    from_name = os.getenv("OTP_FROM_NAME", "Yug by Arthaura")

    subject, html, text = _render_email(purpose, code)
    message = Mail(
        from_email=(from_email, from_name),
        to_emails=to_email,
        subject=subject,
        html_content=html,
        plain_text_content=text,
    )

    sg = sendgrid.SendGridAPIClient(api_key=api_key)
    response = sg.send(message)

    if response.status_code not in (200, 202):
        log.error(
            "SendGrid returned %s for %s: %s",
            response.status_code, to_email, response.body,
        )
        raise RuntimeError(f"SendGrid delivery failed: HTTP {response.status_code}")

    log.info("OTP email sent via SendGrid to %s (purpose=%s, status=%s)",
             to_email, purpose, response.status_code)


def _print_dev_banner(email: str, purpose: str, code: str) -> None:
    """Make dev-mode OTP highly visible in logs."""
    bar = "═" * 60
    log.warning(
        "\n%s\n  YUG  ·  DEV OTP  (purpose=%s)\n  %s\n  Code: %s   →   expires in 10 minutes\n%s",
        bar, purpose, email, code, bar,
    )


async def _dispatch_otp_email(email: str, purpose: str, code: str) -> None:
    """Route OTP delivery to the configured backend."""
    backend = os.getenv("OTP_EMAIL_BACKEND", "log")

    if backend == "sendgrid":
        await asyncio.to_thread(_send_otp_sendgrid, email, purpose, code)
    else:
        # Development — print a prominent banner so the OTP is easy to copy
        _print_dev_banner(email, purpose, code)


# ── Public API ────────────────────────────────────────────────────────────────

async def issue_otp(
    email: str,
    redis: aioredis.Redis,
    purpose: str = OTP_PURPOSE_RESET,
) -> str:
    """Generate a fresh OTP, store in Redis, dispatch email, return code."""
    if purpose not in VALID_PURPOSES:
        raise ValueError(f"Invalid OTP purpose: {purpose!r}. Allowed: {VALID_PURPOSES}")

    code = _generate_otp()
    pipe = redis.pipeline()
    pipe.setex(_otp_key(purpose, email), _OTP_TTL, code)
    pipe.setex(_attempts_key(purpose, email), _OTP_TTL, str(_MAX_ATTEMPTS))
    await pipe.execute()

    await _dispatch_otp_email(email, purpose, code)
    return code


async def verify_otp(
    email: str,
    code: str,
    redis: aioredis.Redis,
    purpose: str = OTP_PURPOSE_RESET,
) -> bool:
    """Return True if OTP matches. Decrements attempts; deletes on success."""
    if purpose not in VALID_PURPOSES:
        return False

    stored = await redis.get(_otp_key(purpose, email))
    if stored is None:
        return False  # expired or never issued

    attempts_raw = await redis.get(_attempts_key(purpose, email))
    attempts = int(attempts_raw) if attempts_raw else 0
    if attempts <= 0:
        return False  # locked out

    if stored != code:
        await redis.decr(_attempts_key(purpose, email))
        return False

    # Success — delete OTP so it can't be reused
    pipe = redis.pipeline()
    pipe.delete(_otp_key(purpose, email))
    pipe.delete(_attempts_key(purpose, email))
    await pipe.execute()
    return True


async def otp_remaining_ttl(
    email: str,
    redis: aioredis.Redis,
    purpose: str = OTP_PURPOSE_RESET,
) -> int:
    """Seconds until the OTP expires (0 if not found)."""
    ttl = await redis.ttl(_otp_key(purpose, email))
    return max(0, ttl)
