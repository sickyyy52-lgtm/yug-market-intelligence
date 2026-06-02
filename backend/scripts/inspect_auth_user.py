from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
from pathlib import Path

import redis.asyncio as aioredis

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from services.yug_api.user_store import inspect_user_auth_state


async def _main() -> None:
    parser = argparse.ArgumentParser(description="Inspect and self-heal a Yug API auth user record.")
    parser.add_argument("email", help="User email to inspect")
    args = parser.parse_args()

    redis_url = os.getenv("REDIS_URL", "redis://localhost:6379")
    redis = aioredis.from_url(redis_url, decode_responses=True)
    try:
        state = await inspect_user_auth_state(args.email, redis)
    finally:
        await redis.aclose()

    print(json.dumps(state, indent=2, sort_keys=True))


if __name__ == "__main__":
    asyncio.run(_main())
