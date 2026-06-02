#!/usr/bin/env python3
"""Seed the beta allowlist from a text file (one email per line).

Usage:
  python scripts/ops/seed_allowlist.py --file beta_invitees.txt [--redis-url redis://localhost:6379]

The file should contain one email address per line. Blank lines and lines
starting with '#' are ignored.
"""
import argparse
import asyncio
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "../.."))


async def seed(emails: list[str], redis_url: str) -> None:
    import redis.asyncio as aioredis
    from backend.services.yug_api.auth.beta_allowlist import add_to_allowlist, allowlist_count

    redis = aioredis.from_url(redis_url, decode_responses=True)
    for email in emails:
        await add_to_allowlist(email, redis)
        print(f"  + {email}")

    total = await allowlist_count(redis)
    await redis.aclose()
    print(f"\nDone. Beta allowlist now has {total} entries.")


def main() -> None:
    parser = argparse.ArgumentParser(description="Seed the Yug beta allowlist")
    parser.add_argument("--file", required=True, help="Path to file with one email per line")
    parser.add_argument(
        "--redis-url",
        default=os.getenv("REDIS_URL", "redis://localhost:6379"),
        help="Redis connection URL",
    )
    args = parser.parse_args()

    with open(args.file) as f:
        emails = [
            line.strip().lower()
            for line in f
            if line.strip() and not line.strip().startswith("#")
        ]

    if not emails:
        print("No emails found in file.")
        sys.exit(1)

    print(f"Seeding {len(emails)} emails to allowlist at {args.redis_url}...\n")
    asyncio.run(seed(emails, args.redis_url))


if __name__ == "__main__":
    main()
