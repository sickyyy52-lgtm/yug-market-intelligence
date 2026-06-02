"""Redis-backed user store.

Each user is stored as a Redis hash:  user:{user_id}  →  JSON blob
Email → user_id index:               user_email:{email} → user_id

Fields:
  user_id, email, tier, scope, preferences, created_at, last_login,
  password_hash    — bcrypt hash (added in password-auth migration)
  email_verified   — bool, maintained for compatibility; new password users default to True

No relational DB in CP07 — migrated to TimescaleDB in CP11.
"""
from __future__ import annotations

import json
import logging
import re
import uuid

import redis.asyncio as aioredis

from .auth.passwords import hash_password, verify_password
from .admin_identity import is_admin_email
from .schemas.user import UserPreferences, UserProfile

log = logging.getLogger(__name__)

_DEFAULT_SCOPE = ["signal:read", "brief:read", "planner:read", "understanding:read"]
_ADMIN_SCOPE = "admin:write"
_VALID_TIERS = {"beta", "free", "pro", "institutional"}
_BCRYPT_HASH_RE = re.compile(r"^\$2[aby]\$\d{2}\$[./A-Za-z0-9]{53}$")


class UserStoreAuthStateError(ValueError):
    """Controlled user-store auth error for corrupted or incomplete records."""

    def __init__(self, kind: str, message: str) -> None:
        super().__init__(message)
        self.kind = kind


def _user_key(user_id: str) -> str:
    return f"user:{user_id}"


def _email_index_key(email: str) -> str:
    return f"user_email:{email.lower()}"


async def get_user_by_email(email: str, redis: aioredis.Redis) -> UserProfile | None:
    normalised_email = _normalise_email(email)
    canonical_key = _email_index_key(normalised_email)
    user_id = await redis.get(canonical_key)
    if user_id:
        user = await _resolve_user_for_email(
            requested_email=normalised_email,
            user_id=user_id,
            redis=redis,
            source_key=canonical_key,
        )
        if user:
            return user

    async for key in redis.scan_iter(match="user_email:*"):
        indexed_email = key.split("user_email:", 1)[-1]
        if _normalise_email(indexed_email) != normalised_email:
            continue
        legacy_user_id = await redis.get(key)
        if not legacy_user_id:
            continue
        user = await _resolve_user_for_email(
            requested_email=normalised_email,
            user_id=legacy_user_id,
            redis=redis,
            source_key=key,
        )
        if user:
            return user

    data = await _scan_user_records_by_email(normalised_email, redis)
    if not data:
        return None
    user = _profile_from_data(data)
    await _ensure_email_index(user.email, user.user_id, redis)
    return user


async def get_user_by_id(user_id: str, redis: aioredis.Redis) -> UserProfile | None:
    data = await _get_raw(user_id, redis)
    if not data:
        return None
    return _profile_from_data(data)


async def _get_raw(user_id: str, redis: aioredis.Redis) -> dict | None:
    raw = await redis.get(_user_key(user_id))
    if not raw:
        return None
    try:
        original = json.loads(raw)
    except json.JSONDecodeError:
        log.warning(
            "user_store: invalid json user record user_id=%s redis_key=%s",
            user_id,
            _user_key(user_id),
        )
        return None
    if not isinstance(original, dict):
        log.warning(
            "user_store: invalid user record type user_id=%s redis_key=%s record_type=%s",
            user_id,
            _user_key(user_id),
            type(original).__name__,
        )
        return None
    data = _normalise_raw_user(original, fallback_user_id=user_id)
    if data != original:
        await _write_raw_user(data, redis)
        log.info(
            "user_store: repaired legacy user record user_id=%s email=%s fields=%s",
            data["user_id"],
            data["email"],
            ", ".join(_diff_fields(original, data)),
        )
    return data


async def get_password_hash(email: str, redis: aioredis.Redis) -> str | None:
    """Return the stored bcrypt hash for an email."""
    normalised_email = _normalise_email(email)
    user = await get_user_by_email(normalised_email, redis)
    if not user:
        return None
    return await get_password_hash_by_user_id(user.user_id, redis)


async def get_password_hash_by_user_id(user_id: str, redis: aioredis.Redis) -> str | None:
    """Return the stored bcrypt hash for an existing user ID."""
    raw = await _get_raw(user_id, redis)
    if not raw:
        return None
    password_hash = str(raw.get("password_hash") or "").strip()
    if not password_hash:
        log.warning(
            "user_store: missing password hash user_id=%s redis_key=%s",
            user_id,
            _user_key(user_id),
        )
        raise UserStoreAuthStateError(
            "missing_password_hash",
            f"Missing password hash for user {user_id}",
        )
    if not _is_valid_password_hash(password_hash):
        log.warning(
            "user_store: invalid password hash user_id=%s redis_key=%s",
            user_id,
            _user_key(user_id),
        )
        raise UserStoreAuthStateError(
            "invalid_password_hash",
            f"Invalid password hash for user {user_id}",
        )
    return password_hash


async def is_email_verified(email: str, redis: aioredis.Redis) -> bool:
    user = await get_user_by_email(email, redis)
    if not user:
        return False
    raw = await _get_raw(user.user_id, redis)
    return bool(raw.get("email_verified", False)) if raw else False


async def create_user(
    email: str,
    password_hash: str,
    redis: aioredis.Redis,
    *,
    full_name: str | None = None,
    phone_number: str | None = None,
    tier: str = "beta",
    scope: list[str] | None = None,
    email_verified: bool = True,
) -> UserProfile:
    """Create a brand-new user. Raises ValueError if email already exists."""
    email = _normalise_email(email)
    existing = await get_user_by_email(email, redis)
    if existing:
        raise ValueError(f"User with email {email} already exists.")

    uid = str(uuid.uuid4())
    default_scope = _normalise_scope(scope, email=email)
    now = _now_iso()
    role = _normalise_role(raw_role=None, email=email, scope=default_scope)
    data = {
        "user_id": uid,
        "email": email,
        "full_name": _normalise_full_name(full_name, email=email),
        "phone_number": _normalise_phone_number(phone_number),
        "tier": _normalise_tier(tier, role),
        "scope": default_scope,
        "preferences": UserPreferences().model_dump(),
        "created_at": now,
        "last_login": now,
        "password_hash": password_hash,
        "email_verified": email_verified,
        "role": role,
    }
    await _write_raw_user(data, redis)

    return UserProfile(
        user_id=uid,
        email=email,
        full_name=data["full_name"],
        phone_number=data["phone_number"] or None,
        tier=data["tier"],
        scope=default_scope,
        preferences=UserPreferences(),
        created_at=now,
        last_login=now,
    )


async def mark_email_verified(email: str, redis: aioredis.Redis) -> bool:
    """Flip email_verified=True for the given email. Returns True if changed."""
    user = await get_user_by_email(email, redis)
    if not user:
        return False
    raw = await _get_raw(user.user_id, redis)
    if not raw or raw.get("email_verified"):
        return False
    raw["email_verified"] = True
    raw["last_login"] = _now_iso()
    await _write_raw_user(raw, redis)
    return True


async def update_password_hash(
    email: str,
    new_password_hash: str,
    redis: aioredis.Redis,
) -> bool:
    """Update an existing user's bcrypt hash. Returns True on success."""
    user = await get_user_by_email(email, redis)
    if not user:
        return False
    raw = await _get_raw(user.user_id, redis)
    if not raw:
        return False
    raw["password_hash"] = new_password_hash
    await _write_raw_user(raw, redis)
    return True


async def touch_last_login(user_id: str, redis: aioredis.Redis) -> None:
    """Update the last_login timestamp."""
    raw = await _get_raw(user_id, redis)
    if not raw:
        return
    raw["last_login"] = _now_iso()
    await _write_raw_user(raw, redis)


# ── Backwards-compat / OAuth ──────────────────────────────────────────────────

async def upsert_user(
    email: str,
    redis: aioredis.Redis,
    tier: str = "beta",
    scope: list[str] | None = None,
    user_id: str | None = None,
) -> UserProfile:
    """Create-or-fetch a user without password (used by Google OAuth flow).

    OAuth users have no password_hash and are auto-verified (Google already
    verified the email). They can set a password later via forgot-password.
    """
    email = _normalise_email(email)
    existing = await get_user_by_email(email, redis)
    if existing:
        await touch_last_login(existing.user_id, redis)
        return existing

    uid = user_id or str(uuid.uuid4())
    default_scope = _normalise_scope(scope, email=email)
    now = _now_iso()
    role = _normalise_role(raw_role=None, email=email, scope=default_scope)
    data = {
        "user_id": uid,
        "email": email,
        "full_name": _normalise_full_name(None, email=email),
        "phone_number": "",
        "tier": _normalise_tier(tier, role),
        "scope": default_scope,
        "preferences": UserPreferences().model_dump(),
        "created_at": now,
        "last_login": now,
        "password_hash": "",
        "email_verified": True,     # OAuth providers verify email
        "role": role,
    }
    await _write_raw_user(data, redis)

    return UserProfile(
        user_id=uid,
        email=email,
        full_name=data["full_name"],
        phone_number=data["phone_number"] or None,
        tier=data["tier"],
        scope=default_scope,
        preferences=UserPreferences(),
        created_at=now,
        last_login=now,
    )


async def update_preferences(
    user_id: str,
    updates: dict,
    redis: aioredis.Redis,
) -> UserProfile | None:
    raw = await _get_raw(user_id, redis)
    if not raw:
        return None
    prefs = raw.get("preferences", {})
    prefs.update({key: value for key, value in updates.items() if value is not None})
    raw["preferences"] = prefs
    await _write_raw_user(raw, redis)
    return await get_user_by_id(user_id, redis)


async def update_user_profile(
    user_id: str,
    redis: aioredis.Redis,
    *,
    full_name: str | None = None,
    phone_number: str | None = None,
    email: str | None = None,
) -> UserProfile | None:
    raw = await _get_raw(user_id, redis)
    if not raw:
        return None

    old_email = _normalise_email(raw.get("email"))
    next_email = old_email
    if email is not None:
        next_email = _normalise_email(email)
        if not next_email:
            raise ValueError("Email cannot be blank.")
        if next_email != old_email:
            if is_admin_email(old_email):
                raise PermissionError("Admin email cannot be changed.")
            existing = await get_user_by_email(next_email, redis)
            if existing and existing.user_id != user_id:
                raise ValueError("Email is already in use.")
            raw["email"] = next_email

    if full_name is not None:
        normalised_name = _normalise_full_name(full_name, email=raw["email"])
        if not normalised_name:
            raise ValueError("Full name cannot be blank.")
        raw["full_name"] = normalised_name

    if phone_number is not None:
        raw["phone_number"] = _normalise_phone_number(phone_number)

    await _write_raw_user(raw, redis)
    if next_email != old_email:
        await _delete_email_index(_email_index_key(old_email), redis)
    return await get_user_by_id(user_id, redis)


async def ensure_admin_account(
    email: str,
    password: str,
    redis: aioredis.Redis,
) -> UserProfile:
    """Create or reconcile the configured admin account from the configured password."""
    email = _normalise_email(email)
    existing = await get_user_by_email(email, redis)
    if not existing:
        return await create_user(
            email=email,
            password_hash=hash_password(password),
            redis=redis,
            tier="institutional",
            scope=[*_DEFAULT_SCOPE, _ADMIN_SCOPE],
            email_verified=True,
        )

    raw = await _get_raw(existing.user_id, redis)
    if raw is None:
        raise ValueError(f"Admin account {email} disappeared during reconciliation")

    changed_fields: list[str] = []
    if raw.get("tier") != "institutional":
        raw["tier"] = "institutional"
        changed_fields.append("tier")

    scope = _normalise_scope(raw.get("scope"), email=email, force_admin=True)
    if scope != raw.get("scope"):
        raw["scope"] = scope
        changed_fields.append("scope")

    if raw.get("role") != "admin":
        raw["role"] = "admin"
        changed_fields.append("role")

    if not _coerce_bool(raw.get("email_verified"), default=False):
        raw["email_verified"] = True
        changed_fields.append("email_verified")

    stored_password_hash = str(raw.get("password_hash") or "").strip()
    if not stored_password_hash or not verify_password(password, stored_password_hash):
        raw["password_hash"] = hash_password(password)
        changed_fields.append("password_hash")

    if changed_fields:
        await _write_raw_user(raw, redis)
        log.info(
            "user_store: reconciled admin account email=%s fields=%s",
            email,
            ", ".join(changed_fields),
        )

    user = await get_user_by_id(raw["user_id"], redis)
    if user is None:
        raise ValueError(f"Admin account {email} could not be reloaded after reconciliation")
    return user


async def _write_raw_user(data: dict, redis: aioredis.Redis) -> None:
    data = _normalise_raw_user(data, fallback_user_id=str(data.get("user_id") or ""))
    pipe = redis.pipeline()
    pipe.set(_user_key(data["user_id"]), json.dumps(data))
    pipe.set(_email_index_key(data["email"]), data["user_id"])
    await pipe.execute()


async def _ensure_email_index(email: str, user_id: str, redis: aioredis.Redis) -> None:
    email_key = _email_index_key(email)
    indexed_user_id = await redis.get(email_key)
    if indexed_user_id == user_id:
        return
    await _write_email_index(email, user_id, redis)
    log.info(
        "user_store: repaired canonical email index email=%s redis_key=%s previous_user_id=%s user_id=%s",
        email,
        email_key,
        indexed_user_id,
        user_id,
    )


async def _write_email_index(email: str, user_id: str, redis: aioredis.Redis) -> None:
    pipe = redis.pipeline()
    pipe.set(_email_index_key(email), user_id)
    await pipe.execute()


async def _delete_email_index(index_key: str, redis: aioredis.Redis) -> None:
    pipe = redis.pipeline()
    pipe.delete(index_key)
    await pipe.execute()


async def _resolve_user_for_email(
    requested_email: str,
    user_id: str,
    redis: aioredis.Redis,
    *,
    source_key: str,
) -> UserProfile | None:
    data = await _get_raw(user_id, redis)
    if not data:
        await _delete_email_index(source_key, redis)
        log.warning(
            "user_store: stale email index missing user email=%s user_id=%s source_key=%s",
            requested_email,
            user_id,
            source_key,
        )
        return None
    actual_email = _normalise_email(data.get("email"))
    if actual_email != requested_email:
        await _ensure_email_index(actual_email, data["user_id"], redis)
        await _delete_email_index(source_key, redis)
        log.warning(
            "user_store: stale email index mismatch requested_email=%s actual_email=%s user_id=%s source_key=%s",
            requested_email,
            actual_email,
            data["user_id"],
            source_key,
        )
        return None
    await _ensure_email_index(actual_email, data["user_id"], redis)
    return _profile_from_data(data)


async def _scan_user_records_by_email(email: str, redis: aioredis.Redis) -> dict | None:
    async for key in redis.scan_iter(match="user:*"):
        raw = await redis.get(key)
        if not raw:
            continue
        try:
            original = json.loads(raw)
        except json.JSONDecodeError:
            log.warning("user_store: invalid json during email scan redis_key=%s", key)
            continue
        if not isinstance(original, dict):
            log.warning(
                "user_store: invalid record type during email scan redis_key=%s record_type=%s",
                key,
                type(original).__name__,
            )
            continue
        fallback_user_id = key.split("user:", 1)[-1]
        data = _normalise_raw_user(original, fallback_user_id=fallback_user_id)
        if _normalise_email(data.get("email")) != email:
            continue
        await _write_raw_user(data, redis)
        log.info(
            "user_store: recovered user by record scan email=%s user_id=%s redis_key=%s",
            email,
            data["user_id"],
            key,
        )
        return data
    return None


async def inspect_user_auth_state(email: str, redis: aioredis.Redis) -> dict:
    """Inspect and self-heal a user's auth record without requiring redis-cli."""
    normalised_email = _normalise_email(email)
    email_index_key = _email_index_key(normalised_email)
    index_user_id_before = await redis.get(email_index_key)
    user = await get_user_by_email(normalised_email, redis)
    index_user_id_after = await redis.get(email_index_key)
    user_id = user.user_id if user else ""
    user_key = _user_key(user_id) if user_id else ""
    raw = await _get_raw(user_id, redis) if user_id else None
    password_hash = str(raw.get("password_hash") or "").strip() if raw else ""
    return {
        "email": normalised_email,
        "email_index_key": email_index_key,
        "email_index_user_id_before": index_user_id_before,
        "email_index_user_id_after": index_user_id_after,
        "user_exists": user is not None,
        "user_id": user_id,
        "user_key": user_key,
        "record_email": raw.get("email") if raw else "",
        "full_name": raw.get("full_name") if raw else "",
        "phone_number": raw.get("phone_number") if raw else "",
        "role": raw.get("role") if raw else "",
        "tier": raw.get("tier") if raw else "",
        "scope": raw.get("scope") if raw else [],
        "email_verified": bool(raw.get("email_verified")) if raw else False,
        "password_hash_exists": bool(password_hash),
        "password_hash_valid": _is_valid_password_hash(password_hash),
        "password_hash_prefix": password_hash[:7] if password_hash else "",
    }


def _profile_from_data(data: dict) -> UserProfile:
    prefs = UserPreferences(**data.get("preferences", {}))
    return UserProfile(
        user_id=data["user_id"],
        email=data["email"],
        full_name=data.get("full_name", ""),
        phone_number=data.get("phone_number") or None,
        tier=data.get("tier", "beta"),
        scope=data.get("scope", []),
        preferences=prefs,
        created_at=data.get("created_at", ""),
        last_login=data.get("last_login", ""),
    )


def _normalise_raw_user(raw: dict, *, fallback_user_id: str | None = None) -> dict:
    email = _normalise_email(raw.get("email"))
    scope = _normalise_scope(raw.get("scope"), email=email)
    role = _normalise_role(raw.get("role"), email=email, scope=scope)
    scope = _normalise_scope(scope, email=email, force_admin=(role == "admin"))
    created_at = raw.get("created_at", "")
    last_login = raw.get("last_login") or created_at
    preferences = raw.get("preferences")
    if not isinstance(preferences, dict):
        preferences = UserPreferences().model_dump()

    data = {key: value for key, value in raw.items() if key not in {"id", "hashed_password", "is_verified"}}
    data.update({
        "user_id": str(raw.get("user_id") or raw.get("id") or fallback_user_id or uuid.uuid4()),
        "email": email,
        "full_name": _normalise_full_name(raw.get("full_name"), email=email),
        "phone_number": _normalise_phone_number(raw.get("phone_number", raw.get("phone"))),
        "tier": _normalise_tier(raw.get("tier"), role),
        "scope": scope,
        "preferences": preferences,
        "created_at": created_at,
        "last_login": last_login,
        "password_hash": str(raw.get("password_hash") or raw.get("hashed_password") or ""),
        "email_verified": _coerce_bool(
            raw.get("email_verified", raw.get("is_verified", False)),
            default=False,
        ),
        "role": role,
    })
    return data


def _normalise_email(email: str | None) -> str:
    return (email or "").strip().lower()


def _normalise_full_name(full_name: object, *, email: str) -> str:
    text = str(full_name or "").strip()
    if text:
        return " ".join(part.capitalize() for part in text.split())
    return _derive_name_from_email(email)


def _derive_name_from_email(email: str) -> str:
    local = (email.split("@")[0] if email else "").strip()
    if not local:
        return "Analyst"
    pieces = [part for part in re.split(r"[._-]+", local) if part]
    if not pieces:
        return "Analyst"
    return " ".join(piece[:1].upper() + piece[1:] for piece in pieces)


def _normalise_phone_number(phone_number: object) -> str:
    return str(phone_number or "").strip()


def _normalise_scope(
    scope: object,
    *,
    email: str,
    force_admin: bool = False,
) -> list[str]:
    if isinstance(scope, str):
        items = [part.strip() for part in scope.split(",")]
    elif isinstance(scope, (list, tuple, set)):
        items = [str(part).strip() for part in scope]
    else:
        items = []

    normalised: list[str] = []
    for item in items:
        if item and item not in normalised:
            normalised.append(item)

    if not normalised:
        normalised = _DEFAULT_SCOPE.copy()

    if force_admin or is_admin_email(email):
        if _ADMIN_SCOPE not in normalised:
            normalised.append(_ADMIN_SCOPE)

    return normalised


def _normalise_role(raw_role: object, *, email: str, scope: list[str]) -> str:
    role = str(raw_role or "").strip().lower()
    if role == "admin" or is_admin_email(email) or _ADMIN_SCOPE in scope:
        return "admin"
    return "user"


def _normalise_tier(raw_tier: object, role: str) -> str:
    tier = str(raw_tier or "").strip().lower()
    if role == "admin":
        return "institutional"
    return tier if tier in _VALID_TIERS else "beta"


def _is_valid_password_hash(password_hash: str) -> bool:
    return bool(_BCRYPT_HASH_RE.fullmatch(password_hash or ""))


def _coerce_bool(value: object, *, default: bool) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return bool(value)
    if isinstance(value, str):
        lowered = value.strip().lower()
        if lowered in {"1", "true", "yes", "y", "on"}:
            return True
        if lowered in {"0", "false", "no", "n", "off"}:
            return False
    return default


def _diff_fields(original: dict, normalised: dict) -> list[str]:
    fields = {
        *original.keys(),
        *normalised.keys(),
        "full_name",
        "phone_number",
        "password_hash",
        "email_verified",
        "role",
        "scope",
        "tier",
        "email",
        "user_id",
    }
    changed: list[str] = []
    for field in sorted(fields):
        if original.get(field) != normalised.get(field):
            changed.append(field)
    return changed


def _now_iso() -> str:
    import datetime
    return datetime.datetime.utcnow().isoformat() + "Z"
