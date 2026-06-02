"""Per-market IV history with IV Rank computation.

Storage:
  iv_history:{market_id}  — Redis list of last 30 daily IV samples (oldest first)
                            each entry: {"date": "2026-05-18", "iv_pct": 14.2}

IV Rank percentile: where today's IV sits within the 30-day range, expressed 0–100.
  IV Rank = (today − min_30d) / (max_30d − min_30d) × 100

Bootstrap behaviour:
  In production, samples are written by a 15:40 IST cron after market close.
  In dev mode, the history is synthesised on first read (deterministic per market)
  so the Understanding screen has a meaningful IV Rank from day one.
"""
from __future__ import annotations

import json
import logging
import os
import random
import time
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import redis.asyncio as aioredis

from ..mbp_registry import get_profile

log = logging.getLogger(__name__)
IST = ZoneInfo("Asia/Kolkata")

_HISTORY_DAYS = 30
_TTL_SEC = 60 * 24 * 3600   # 60 days; covers two full IV windows


@dataclass
class IVRank:
    market_id: str
    today_pct: float
    min_30d_pct: float
    max_30d_pct: float
    avg_30d_pct: float
    rank_percentile: int     # 0–100
    samples_count: int
    label: str               # human label e.g. "Above average"
    source: str              # "synthesized" or "live"


class IVHistory:
    """Per-market IV history — append-only sampling, percentile readout."""

    def __init__(self, redis: aioredis.Redis):
        self._redis = redis

    @staticmethod
    def _key(market_id: str) -> str:
        return f"iv_history:{market_id}"

    async def append_sample(self, market_id: str, iv_pct: float,
                            sample_date: date | None = None) -> None:
        """Add today's sample to the history (deduplicated by date)."""
        d = (sample_date or datetime.now(IST).date()).isoformat()
        existing = await self._read_list(market_id)
        # Replace any same-date entry, keep oldest first
        existing = [s for s in existing if s.get("date") != d]
        existing.append({"date": d, "iv_pct": round(iv_pct, 2)})
        # Cap at HISTORY_DAYS
        existing = existing[-_HISTORY_DAYS:]
        await self._redis.setex(self._key(market_id), _TTL_SEC,
                                json.dumps(existing))

    async def get_rank(self, market_id: str, today_iv_pct: float) -> IVRank:
        """Return IV Rank for today.  Bootstraps synthetic history in dev mode."""
        samples = await self._read_list(market_id)
        if len(samples) < 10 and _is_dev():
            samples = self._synthesise_history(market_id)
            await self._redis.setex(self._key(market_id), _TTL_SEC,
                                    json.dumps(samples))

        vals = [s["iv_pct"] for s in samples] if samples else []
        if not vals:
            return IVRank(
                market_id=market_id,
                today_pct=round(today_iv_pct, 2),
                min_30d_pct=0.0, max_30d_pct=0.0, avg_30d_pct=0.0,
                rank_percentile=0, samples_count=0,
                label="Insufficient history",
                source="synthesized" if _is_dev() else "live",
            )

        lo, hi = min(vals), max(vals)
        avg = sum(vals) / len(vals)
        if hi - lo < 0.01:
            rank = 50
        else:
            rank = int((today_iv_pct - lo) / (hi - lo) * 100)
            rank = max(0, min(100, rank))

        return IVRank(
            market_id=market_id,
            today_pct=round(today_iv_pct, 2),
            min_30d_pct=round(lo, 2),
            max_30d_pct=round(hi, 2),
            avg_30d_pct=round(avg, 2),
            rank_percentile=rank,
            samples_count=len(vals),
            label=_rank_label(rank),
            source="synthesized" if _is_dev() else "live",
        )

    async def _read_list(self, market_id: str) -> list[dict]:
        try:
            raw = await self._redis.get(self._key(market_id))
            return json.loads(raw) if raw else []
        except Exception:
            log.debug("IVHistory: read failed for %s", market_id, exc_info=True)
            return []

    def _synthesise_history(self, market_id: str) -> list[dict]:
        """Generate 30 deterministic IV samples around the MBP baseline."""
        profile = get_profile(market_id)
        today = datetime.now(IST).date()
        seed = abs(hash(f"iv_history|{market_id}|{today.isoformat()}")) & 0xFFFFFFFF
        rng = random.Random(seed)

        samples = []
        # Random walk around MBP typical_iv, ±20% range
        current = profile.typical_iv_pct
        for i in range(_HISTORY_DAYS):
            sample_day = today - timedelta(days=(_HISTORY_DAYS - i))
            # Walk: small step + slight mean reversion
            step = rng.uniform(-0.8, 0.8)
            current = current * 0.92 + profile.typical_iv_pct * 0.08 + step
            current = max(8.0, min(45.0, current))
            samples.append({
                "date": sample_day.isoformat(),
                "iv_pct": round(current, 2),
            })
        return samples


def _rank_label(rank: int) -> str:
    if rank >= 80: return "Elevated — options expensive"
    if rank >= 60: return "Above average"
    if rank >= 40: return "Near average"
    if rank >= 20: return "Below average"
    return "Low — options cheap"


def _is_dev() -> bool:
    return os.getenv("ENVIRONMENT", "development") == "development"


# ── Module singleton ────────────────────────────────────────────────────────
_INSTANCE: IVHistory | None = None


def configure(redis: aioredis.Redis) -> None:
    global _INSTANCE
    _INSTANCE = IVHistory(redis)


def get_iv_history() -> IVHistory:
    if _INSTANCE is None:
        raise RuntimeError("IVHistory not configured. Call greeks.iv_history.configure(redis).")
    return _INSTANCE
