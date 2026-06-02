"""Admin identity — single source of truth for who is an admin.

V1 has exactly one admin: the founder.  Driven by ADMIN_EMAIL env var with a
sane default so the system still works in dev without configuration.

Used by:
  · main.py lifespan — seeds the admin user on first boot
  · routers/user.py /me endpoint — sets is_admin flag on the response
  · routers/admin.py /dhan/token endpoints — gates rotation by email
"""
from __future__ import annotations

import os

DEFAULT_ADMIN_EMAIL = "adityashelar1206@gmail.com"
# Default admin password — STRONG, deterministic so it survives redeploys
# until the admin changes it.  Override with ADMIN_DEFAULT_PASSWORD env var
# in Render for a custom value.  Format: meets is_strong() requirements
# (upper, lower, digit, ≥8 chars).
DEFAULT_ADMIN_PASSWORD = "YugAdmin2026!"


def admin_email() -> str:
    """Email of the sole admin user. Lowercase-normalised."""
    return os.getenv("ADMIN_EMAIL", DEFAULT_ADMIN_EMAIL).strip().lower()


def admin_default_password() -> str:
    """Password seeded on first boot if no admin user exists yet."""
    return os.getenv("ADMIN_DEFAULT_PASSWORD", DEFAULT_ADMIN_PASSWORD)


def is_admin_email(email: str | None) -> bool:
    """True when the given email matches the configured admin."""
    if not email:
        return False
    return email.strip().lower() == admin_email()
