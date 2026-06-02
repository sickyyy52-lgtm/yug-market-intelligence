from __future__ import annotations

import argparse
import asyncio
import json

import redis.asyncio as aioredis


def _normalise_email(email: str) -> str:
    return email.strip().lower()


def _mask_password_hash(password_hash: str) -> str:
    if not password_hash:
        return "<missing>"
    if len(password_hash) <= 14:
        return password_hash
    return f"{password_hash[:7]}...{password_hash[-7:]}"


async def _lookup_user_id(email: str, redis: aioredis.Redis) -> str | None:
    canonical_key = f"user_email:{email}"
    user_id = await redis.get(canonical_key)
    if user_id:
        return user_id

    async for key in redis.scan_iter(match="user_email:*"):
        indexed_email = key.split("user_email:", 1)[-1]
        if _normalise_email(indexed_email) == email:
            return await redis.get(key)
    return None


async def _main() -> None:
    parser = argparse.ArgumentParser(description="Inspect a Yug API Redis user record by email.")
    parser.add_argument("email", help="User email to inspect")
    args = parser.parse_args()

    email = _normalise_email(args.email)
    email_key = f"user_email:{email}"
    redis = aioredis.from_url("redis://localhost:6379/0", decode_responses=True)

    try:
        user_id = await _lookup_user_id(email, redis)
        user_key = f"user:{user_id}" if user_id else "<missing>"
        raw_user = await redis.get(user_key) if user_id else None

        data: dict = {}
        if raw_user:
            try:
                parsed = json.loads(raw_user)
                if isinstance(parsed, dict):
                    data = parsed
            except json.JSONDecodeError:
                data = {}

        print(f"user_id: {user_id or '<missing>'}")
        print(f"email: {data.get('email') or email}")
        print(f"role: {data.get('role') or '<missing>'}")
        print(f"tier: {data.get('tier') or '<missing>'}")
        print(f"email_verified: {data.get('email_verified', data.get('is_verified', '<missing>'))}")
        password_hash = str(data.get("password_hash") or data.get("hashed_password") or "")
        print(f"password_hash: {_mask_password_hash(password_hash)}")
        print(f"email_key: {email_key}")
        print(f"user_key: {user_key}")
    except Exception as exc:
        print(f"User inspection failed: {exc}")
    finally:
        await redis.aclose()


if __name__ == "__main__":
    asyncio.run(_main())
