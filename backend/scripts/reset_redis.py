from __future__ import annotations

import asyncio

import redis.asyncio as aioredis


async def _main() -> None:
    redis = aioredis.from_url("redis://localhost:6379/0", decode_responses=True)
    try:
        await redis.flushdb()
        print("Redis reset successful: flushed database 0.")
    except Exception as exc:
        print(f"Redis reset failed: {exc}")
    finally:
        await redis.aclose()


if __name__ == "__main__":
    asyncio.run(_main())
