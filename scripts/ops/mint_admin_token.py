#!/usr/bin/env python3
"""Mint a long-lived admin JWT for use with /api/v1/admin/* endpoints.

Usage:
  python scripts/ops/mint_admin_token.py --email admin@arthaura.in --ttl-days 90

The token is printed to stdout. Store it in a password manager — it cannot be
recovered after minting (the JWT is stateless, no server-side record).

Requires JWT_PRIVATE_KEY or JWT_PRIVATE_KEY_PATH env var to be set.
"""
import argparse
import sys
import os

# Allow running from the repo root
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "../.."))

from backend.services.yug_api.auth.jwt import create_access_token  # noqa: E402


def main() -> None:
    parser = argparse.ArgumentParser(description="Mint a Yug admin JWT")
    parser.add_argument("--email", required=True, help="Admin email address")
    parser.add_argument("--user-id", default="admin", help="User ID to embed in token")
    parser.add_argument("--ttl-days", type=int, default=90, help="Token lifetime in days")
    args = parser.parse_args()

    ttl_seconds = args.ttl_days * 86400
    token = create_access_token(
        user_id=args.user_id,
        email=args.email,
        tier="institutional",
        scope=["signal:read", "brief:read", "planner:read", "understanding:read", "admin:write"],
        ttl=ttl_seconds,
    )

    print(f"\n{'='*60}")
    print(f"  Admin JWT for: {args.email}")
    print(f"  TTL: {args.ttl_days} days")
    print(f"{'='*60}\n")
    print(token)
    print(f"\n{'='*60}")
    print("  Store securely — this cannot be retrieved later.")
    print(f"{'='*60}\n")


if __name__ == "__main__":
    main()
