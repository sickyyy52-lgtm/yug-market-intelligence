"""Open Interest concentration tracker.

What it answers for the Understanding screen:
  "Where is open interest piling up today, and how has it shifted since yesterday?"

Storage:
  oi_concentration:{market_id}:{trading_day}  → JSON snapshot

Production: written by a 15:35 IST cron from the live option chain.
Dev:        deterministic synthesis around the day's spot, varying day-to-day.

Concentration shape per market:
  top_calls: [{strike, oi, day_shift}]  (top 3 strikes by OI)
  top_puts:  [{strike, oi, day_shift}]
  pcr:       Put/Call ratio
"""
from __future__ import annotations

import json
import logging
import os
import random
import time
from dataclasses import asdict, dataclass
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import redis.asyncio as aioredis

from ..mbp_registry import get_profile

log = logging.getLogger(__name__)
IST = ZoneInfo("Asia/Kolkata")

_TTL_SEC = 7 * 24 * 3600   # one week of history is plenty


@dataclass
class OIRow:
    strike: int
    oi: int               # contracts
    day_shift_pct: float  # day-over-day OI change %


@dataclass
class OIConcentration:
    market_id: str
    spot: float
    top_calls: list[OIRow]
    top_puts:  list[OIRow]
    pcr: float            # put/call ratio
    captured_at_ts: int
    source: str           # "synthesized" or "live"


class OITracker:
    def __init__(self, redis: aioredis.Redis):
        self._redis = redis

    @staticmethod
    def _key(market_id: str, day_iso: str) -> str:
        return f"oi_concentration:{market_id}:{day_iso}"

    async def write_snapshot(self, market_id: str, snap: OIConcentration,
                             day: date | None = None) -> None:
        d = (day or datetime.now(IST).date()).isoformat()
        await self._redis.setex(
            self._key(market_id, d),
            _TTL_SEC,
            json.dumps(asdict(snap), default=_serialise),
        )

    async def read_today(self, market_id: str, spot: float,
                          day: date | None = None) -> OIConcentration:
        d = (day or datetime.now(IST).date()).isoformat()
        raw = await self._redis.get(self._key(market_id, d))
        if raw:
            return _from_json(market_id, raw)

        if _is_dev():
            snap = _synthesise(market_id, spot, day)
            await self.write_snapshot(market_id, snap, day)
            return snap

        # No data + not dev — return empty
        return OIConcentration(market_id=market_id, spot=spot, top_calls=[],
                                top_puts=[], pcr=0.0, captured_at_ts=int(time.time()),
                                source="unavailable")


# ── Synthesis (dev mode) ────────────────────────────────────────────────────

def _synthesise(market_id: str, spot: float, day: date | None = None) -> OIConcentration:
    """Plausible OI concentration around current spot.

    Different markets get different magnitudes (lot size matters).
    """
    profile = get_profile(market_id)
    step = profile.strike_step
    atm = round(spot / step) * step

    today = (day or datetime.now(IST).date()).isoformat()
    seed = abs(hash(f"oi|{market_id}|{today}")) & 0xFFFFFFFF
    rng = random.Random(seed)

    # OI scales with lot_size — Bank Nifty has smaller lot size but BIGGER total
    # contracts because of huge participation; we encode this in `oi_scale`.
    oi_scale = {
        "NIFTY_INDEX":     45_000,
        "BANKNIFTY_INDEX": 70_000,
        "SENSEX_INDEX":    18_000,
    }.get(market_id, 30_000)

    def _make_row(strike: int, distance_pct: float, side: str) -> OIRow:
        # OI peaks near ATM and declines with distance
        magnitude = oi_scale * math.exp(-abs(distance_pct) * 2.5)
        oi = int(magnitude * rng.uniform(0.85, 1.15))
        day_shift = rng.uniform(-12, 18) if side == "call" else rng.uniform(-15, 14)
        return OIRow(strike=strike, oi=oi, day_shift_pct=round(day_shift, 1))

    # Top 3 call strikes: ATM+step, ATM+2*step, ATM+3*step
    top_calls = [
        _make_row(atm + step,     +step/spot*100, "call"),
        _make_row(atm + 2 * step, +2*step/spot*100, "call"),
        _make_row(atm + 3 * step, +3*step/spot*100, "call"),
    ]
    # Top 3 put strikes: ATM−step, ATM−2*step, ATM−3*step
    top_puts = [
        _make_row(atm - step,     -step/spot*100, "put"),
        _make_row(atm - 2 * step, -2*step/spot*100, "put"),
        _make_row(atm - 3 * step, -3*step/spot*100, "put"),
    ]

    total_call_oi = sum(r.oi for r in top_calls)
    total_put_oi  = sum(r.oi for r in top_puts)
    pcr = total_put_oi / total_call_oi if total_call_oi > 0 else 1.0

    return OIConcentration(
        market_id=market_id,
        spot=round(spot, 2),
        top_calls=top_calls,
        top_puts=top_puts,
        pcr=round(pcr, 2),
        captured_at_ts=int(time.time()),
        source="synthesized",
    )


# ── (de)serialisation helpers ───────────────────────────────────────────────

def _serialise(o):
    if isinstance(o, OIRow):
        return asdict(o)
    raise TypeError(f"Object of type {type(o)} is not JSON serializable")


def _from_json(market_id: str, raw: str) -> OIConcentration:
    data = json.loads(raw)
    top_calls = [OIRow(**r) for r in data.get("top_calls", [])]
    top_puts  = [OIRow(**r) for r in data.get("top_puts", [])]
    return OIConcentration(
        market_id=data.get("market_id", market_id),
        spot=data.get("spot", 0.0),
        top_calls=top_calls,
        top_puts=top_puts,
        pcr=data.get("pcr", 1.0),
        captured_at_ts=data.get("captured_at_ts", 0),
        source=data.get("source", "live"),
    )


def _is_dev() -> bool:
    return os.getenv("ENVIRONMENT", "development") == "development"


# ── singleton ──────────────────────────────────────────────────────────────
import math   # noqa: E402  — used inside _synthesise above

_INSTANCE: OITracker | None = None


def configure(redis: aioredis.Redis) -> None:
    global _INSTANCE
    _INSTANCE = OITracker(redis)


def get_oi_tracker() -> OITracker:
    if _INSTANCE is None:
        raise RuntimeError("OITracker not configured. Call greeks.oi_tracker.configure(redis).")
    return _INSTANCE
