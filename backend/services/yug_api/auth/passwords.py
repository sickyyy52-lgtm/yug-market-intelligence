"""Password hashing — bcrypt directly (no passlib).

We use the `bcrypt` package directly because the passlib 1.7.x + bcrypt 4.x
combo has a known version-detection bug that breaks hashing in production.
bcrypt's native API is simpler anyway: hashpw + checkpw + gensalt.

Public API:
  hash_password(plain)         → bcrypt hash string
  verify_password(plain, hash) → bool
  is_strong(plain)             → (ok, reason)
"""
from __future__ import annotations

import re

import bcrypt

# bcrypt has a hard 72-byte cap on plaintext input.  We pre-truncate so a
# very long unicode password (e.g. paste of a long random string) doesn't
# raise — the first 72 bytes still give >2^500 of entropy in practice.
_BCRYPT_MAX_BYTES = 72
_ROUNDS = 12          # ~250ms verify on modern CPUs, OWASP-recommended

_MIN_LEN = 8
_MAX_LEN = 128


def _coerce(plain: str) -> bytes:
    """Encode to UTF-8 and truncate to bcrypt's 72-byte cap."""
    return plain.encode("utf-8")[:_BCRYPT_MAX_BYTES]


def hash_password(plain: str) -> str:
    """Return bcrypt hash for the given plaintext password."""
    return bcrypt.hashpw(_coerce(plain), bcrypt.gensalt(rounds=_ROUNDS)).decode("utf-8")


def verify_password(plain: str, hashed: str) -> bool:
    """Constant-time compare of plaintext against stored hash."""
    if not plain or not hashed:
        return False
    try:
        return bcrypt.checkpw(_coerce(plain), hashed.encode("utf-8"))
    except (ValueError, TypeError):
        # Malformed hash, wrong encoding — never True
        return False


def is_strong(plain: str) -> tuple[bool, str]:
    """Cheap strength check. Returns (ok, reason_if_not)."""
    if not plain or len(plain) < _MIN_LEN:
        return False, f"Password must be at least {_MIN_LEN} characters."
    if len(plain) > _MAX_LEN:
        return False, f"Password must be under {_MAX_LEN} characters."
    if plain.lower() == plain:
        return False, "Password must include at least one uppercase letter."
    if plain.upper() == plain:
        return False, "Password must include at least one lowercase letter."
    if not re.search(r"\d", plain):
        return False, "Password must include at least one digit."
    return True, ""
