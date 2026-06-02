"""Append-only audit log of every Signal Stability Layer transition.

Public API:
  configure(redis)                 — wire to shared Redis client at startup
  record_transition(market, ...)   — fire from inside the stability layer
  SignalTransitionAudit.get_for(...)  — admin endpoint reads through this

Entry shape:
  {
    "ts":               1747400000,
    "ts_iso":           "2026-05-18T11:14:32+05:30",
    "from":             "BULLISH",
    "to":               "BEARISH",
    "held_seconds":     7172,
    "raw_state":        "BEARISH",
    "candidate_age_s":  612,
    "bias_confidence":  0.71,
    "instability":      0.18,
    "market_state":     "LIVE",
    "reason":           "candidate persisted for 612s with bucket 4>3",
    "session_id":       "2026-05-18|NIFTY_INDEX|NSE"
  }
"""
from __future__ import annotations

import json
import logging
import time
from dataclasses import dataclass, field, asdict
from datetime import datetime
from typing import Any

import redis.asyncio as aioredis

from ..market_session import MarketClock

log = logging.getLogger(__name__)

_TTL_SEC = 90 * 24 * 3600   # 90 days


# ─────────────────────────────────────────────────────────────────────────────

@dataclass
class TransitionEntry:
    ts: int
    ts_iso: str
    from_state: str
    to_state: str
    held_seconds: int
    raw_state: str
    candidate_age_s: int
    bias_confidence: float
    instability: float
    market_state: str
    reason: str
    session_id: str


# ─────────────────────────────────────────────────────────────────────────────
# Persistence layer
# ─────────────────────────────────────────────────────────────────────────────

class SignalTransitionAudit:
    """Per-market, per-day append-only audit log."""

    def __init__(self, redis: aioredis.Redis):
        self._redis = redis

    @staticmethod
    def _key(market_id: str, trading_day_iso: str) -> str:
        return f"audit:signal_transitions:{market_id}:{trading_day_iso}"

    async def append(self, market_id: str, entry: TransitionEntry) -> None:
        """Append a transition entry to the day's list.  Idempotent on partial failures."""
        day_iso = (MarketClock.trading_day() or MarketClock.now_ist().date()).isoformat()
        key = self._key(market_id, day_iso)
        try:
            await self._redis.rpush(key, json.dumps(_dump(entry)))
            await self._redis.expire(key, _TTL_SEC)
        except Exception:
            log.exception("audit: failed to append transition for %s", market_id)

    async def get_for(self, market_id: str, trading_day_iso: str) -> list[dict[str, Any]]:
        """Read all transitions for a market on a given day."""
        try:
            raw_items = await self._redis.lrange(self._key(market_id, trading_day_iso), 0, -1)
            return [json.loads(r) for r in raw_items]
        except Exception:
            log.exception("audit: failed to read %s %s", market_id, trading_day_iso)
            return []

    async def get_recent(self, market_id: str, limit: int = 50) -> list[dict[str, Any]]:
        """Most-recent N transitions for a market (across today only — cross-day is via per-day reads)."""
        day_iso = (MarketClock.trading_day() or MarketClock.now_ist().date()).isoformat()
        rows = await self.get_for(market_id, day_iso)
        return rows[-limit:]


# ─────────────────────────────────────────────────────────────────────────────
# Module singleton + convenience writer
# ─────────────────────────────────────────────────────────────────────────────
_INSTANCE: SignalTransitionAudit | None = None


def configure(redis: aioredis.Redis) -> None:
    global _INSTANCE
    _INSTANCE = SignalTransitionAudit(redis)


def get_audit() -> SignalTransitionAudit:
    if _INSTANCE is None:
        raise RuntimeError("Audit not configured. Call audit.configure(redis) at startup.")
    return _INSTANCE


async def record_transition(
    *,
    market_id: str,
    from_state: str,
    to_state: str,
    held_seconds: int,
    raw_state: str,
    candidate_age_s: int,
    bias_confidence: float,
    instability: float,
    session_id: str,
    reason: str | None = None,
) -> None:
    """Fire-and-forget audit write.  Safe to call from a hot path."""
    if _INSTANCE is None:
        log.debug("audit: not configured, skipping transition log")
        return
    now = time.time()
    ist_iso = datetime.fromtimestamp(now, MarketClock.now_ist().tzinfo).isoformat()
    entry = TransitionEntry(
        ts=int(now),
        ts_iso=ist_iso,
        from_state=from_state,
        to_state=to_state,
        held_seconds=int(held_seconds),
        raw_state=raw_state,
        candidate_age_s=int(candidate_age_s),
        bias_confidence=round(bias_confidence, 3),
        instability=round(instability, 3),
        market_state=MarketClock.current_state().value,
        reason=reason or _default_reason(from_state, to_state, candidate_age_s),
        session_id=session_id,
    )
    await _INSTANCE.append(market_id, entry)
    log.info("audit: %s %s → %s (held %ds, conf %.2f)",
             market_id, from_state, to_state, held_seconds, bias_confidence)


# ─────────────────────────────────────────────────────────────────────────────
# Helpers
# ─────────────────────────────────────────────────────────────────────────────

def _dump(e: TransitionEntry) -> dict:
    # asdict() but rename field from_state/to_state for clean JSON
    d = asdict(e)
    d["from"] = d.pop("from_state")
    d["to"] = d.pop("to_state")
    return d


def _default_reason(from_s: str, to_s: str, age_s: int) -> str:
    if to_s == "STAND_ASIDE":
        return "downgraded to Stand Aside (confidence / instability threshold)"
    if from_s == "STAND_ASIDE":
        return "recovered from Stand Aside — conditions clarified"
    return f"candidate persisted for {age_s}s — confirmed transition"
