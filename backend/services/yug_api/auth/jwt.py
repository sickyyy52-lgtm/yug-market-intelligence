"""JWT issuance and validation — RS256 asymmetric signing.

Key loading order:
  1. JWT_PRIVATE_KEY env var (PEM string, newlines escaped as \\n)
  2. JWT_PRIVATE_KEY_PATH env var (path to PEM file)
  3. Ephemeral 2048-bit RSA key generated at startup (dev only — logged as WARNING)
"""
from __future__ import annotations

import logging
import os
import time
from dataclasses import dataclass
from typing import Any

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from jose import jwt

from ..admin_identity import is_admin_email

log = logging.getLogger(__name__)

_ALGORITHM = "RS256"
ACCESS_TOKEN_TTL = int(os.getenv("JWT_ACCESS_TTL_SECONDS", "900"))   # 15 min
_ENVIRONMENT = os.getenv("ENVIRONMENT", "development").strip().lower()

_DEFAULT_SCOPES = ["signal:read", "brief:read", "planner:read", "understanding:read"]
_ADMIN_SCOPE = "admin:write"


@dataclass(frozen=True)
class JWTClaims:
    sub: str          # user_id
    email: str
    tier: str         # beta | free | pro | institutional
    scope: list[str]
    iat: int
    exp: int
    jti: str = ""     # unique token ID — used for blocklist on logout
    role: str = "user"


def _load_keys() -> tuple[str, str]:
    """Return (private_key_pem, public_key_pem)."""
    priv_env = os.getenv("JWT_PRIVATE_KEY", "")
    if priv_env:
        priv_pem = priv_env.replace("\\n", "\n")
        priv_obj = serialization.load_pem_private_key(priv_pem.encode(), password=None)
        pub_pem = priv_obj.public_key().public_bytes(
            serialization.Encoding.PEM,
            serialization.PublicFormat.SubjectPublicKeyInfo,
        ).decode()
        return priv_pem, pub_pem

    priv_path = os.getenv("JWT_PRIVATE_KEY_PATH", "")
    if priv_path and os.path.exists(priv_path):
        priv_pem = open(priv_path).read()
        priv_obj = serialization.load_pem_private_key(priv_pem.encode(), password=None)
        pub_pem = priv_obj.public_key().public_bytes(
            serialization.Encoding.PEM,
            serialization.PublicFormat.SubjectPublicKeyInfo,
        ).decode()
        return priv_pem, pub_pem

    if _ENVIRONMENT == "production":
        raise RuntimeError(
            "JWT_PRIVATE_KEY or JWT_PRIVATE_KEY_PATH must be configured in production."
        )

    log.warning(
        "JWT_PRIVATE_KEY not configured — generating ephemeral RSA key. "
        "Tokens will NOT survive restarts. Set JWT_PRIVATE_KEY for production."
    )
    priv_obj = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    priv_pem = priv_obj.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.TraditionalOpenSSL,
        serialization.NoEncryption(),
    ).decode()
    pub_pem = priv_obj.public_key().public_bytes(
        serialization.Encoding.PEM,
        serialization.PublicFormat.SubjectPublicKeyInfo,
    ).decode()
    return priv_pem, pub_pem


_PRIVATE_KEY_PEM, _PUBLIC_KEY_PEM = _load_keys()


def create_access_token(
    user_id: str,
    email: str,
    tier: str = "beta",
    scope: list[str] | None = None,
    role: str | None = None,
    ttl: int = ACCESS_TOKEN_TTL,
) -> str:
    import uuid

    now = int(time.time())
    normalised_email = email.strip().lower()
    token_scope = list(scope or _DEFAULT_SCOPES)
    claims: dict[str, Any] = {
        "sub": user_id,
        "email": normalised_email,
        "tier": tier,
        "scope": token_scope,
        "role": _normalise_role(role, email=normalised_email, scope=token_scope),
        "iat": now,
        "exp": now + ttl,
        "jti": str(uuid.uuid4()),
    }
    return jwt.encode(claims, _PRIVATE_KEY_PEM, algorithm=_ALGORITHM)


def verify_access_token(token: str) -> JWTClaims:
    """Decode and validate JWT. Raises JWTError on any failure."""
    payload = jwt.decode(token, _PUBLIC_KEY_PEM, algorithms=[_ALGORITHM])
    normalised_email = str(payload["email"]).strip().lower()
    return JWTClaims(
        sub=payload["sub"],
        email=normalised_email,
        tier=payload.get("tier", "beta"),
        scope=payload.get("scope", _DEFAULT_SCOPES),
        iat=payload["iat"],
        exp=payload["exp"],
        jti=payload.get("jti", ""),
        role=_normalise_role(
            payload.get("role"),
            email=normalised_email,
            scope=payload.get("scope", _DEFAULT_SCOPES),
        ),
    )


def get_public_key_pem() -> str:
    return _PUBLIC_KEY_PEM


def _normalise_role(role: object, *, email: str, scope: list[str]) -> str:
    value = str(role or "").strip().lower()
    if value == "admin" or _ADMIN_SCOPE in scope or is_admin_email(email):
        return "admin"
    return "user"
