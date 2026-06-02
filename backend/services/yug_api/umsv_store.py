"""Redis-backed UMSV cache with session-aware write guard.

Behaviour:
  set(market_id, data)        — gated by MarketClock. Writes outside writable
                                states are silently rejected (logged as warnings).
                                The store stamps `session_id` and `captured_at`
                                onto every successful write.

  set_force(market_id, data)  — bypasses the gate. ONLY used by:
                                  · tests
                                  · the future Historian archive writer
                                Never call from a request path.

  get(market_id)              — returns the stored UMSV dict, or a stub fallback
                                during LIVE-facing states only.  Returns None when
                                no data exists AND market is closed (so the API
                                can return a "frozen / closed" response cleanly).

  get_with_session(market_id) — same as get() but adds {session_id, captured_at,
                                is_current_session, freshness} for provenance.
"""
from __future__ import annotations

import json
import logging
import os
import random
import time
from typing import Any

import redis.asyncio as aioredis

from shared.schemas.umsv import SignalState, SignalStrengthBucket

from .market_session import (
    LIVE_FACING_STATES,
    MarketClock,
    SessionState,
    build_session_id,
    is_same_session,
)

log = logging.getLogger(__name__)

# Re-exported so other modules don't need a second import path
LIVE_FACING_STATES = LIVE_FACING_STATES

# ── SAV translation table (engine → plain-language bullet) ──────────────────
SAV_TRANSLATIONS: dict[str, dict[str, str]] = {
    "engine_gex": {
        "bullish": "GEX walls support the move",
        "bearish": "GEX walls suppressing upside",
        "neutral": "GEX positioning balanced",
    },
    "engine_spe": {
        "bullish": "Strike pressure aligned with upside",
        "bearish": "Strike pressure aligned with downside",
        "neutral": "Strike pressure mixed",
    },
    "engine_vre": {
        "bullish": "Volatility regime stable",
        "bearish": "Volatility regime stable",
        "neutral": "Volatility calm, range likely",
    },
    "engine_ecf": {
        "bullish": "Capital concentration directional",
        "bearish": "Capital concentration directional",
        "neutral": "Capital flow balanced",
    },
    "engine_die": {
        "bullish": "Decay favoring calls",
        "bearish": "Decay favoring puts",
        "neutral": "Decay neutral",
    },
    "engine_ltf": {
        "bullish": "Liquidity well-positioned",
        "bearish": "Liquidity well-positioned",
        "neutral": "Liquidity balanced",
    },
    "engine_mse": {
        "bullish": "Order flow institutional buying",
        "bearish": "Order flow institutional selling",
        "neutral": "Order flow mixed",
    },
}

BEST_APPROACH: dict[str, str] = {
    "BULLISH": "Favor continuation setups near support. Avoid chasing if price extends sharply.",
    "BEARISH": "Favor downside setups on bounces. Avoid shorting into oversold extremes.",
    "NEUTRAL": "Range strategies workable. Keep positions smaller — no directional edge today.",
    "STAND_ASIDE": "Today is a good day to observe. Yug will update if conditions change.",
}


class UMSVStore:
    """Session-aware UMSV cache.

    Redis key shape:  umsv:{market_id} → JSON
    Each value carries  session_id  and  captured_at  for provenance.
    The key TTL is "until end of trading day + 24h" so frozen signals
    persist across the weekend.
    """

    # During LIVE session: short TTL is fine, fresh data overwrites every 60s.
    # During frozen periods: we extend TTL so Friday's signal survives the weekend.
    _LIVE_TTL_SEC = 10
    _FROZEN_TTL_SEC = 4 * 24 * 3600  # 4 days — covers long weekends with one holiday

    def __init__(self, redis: aioredis.Redis) -> None:
        self._redis = redis

    # ── core read ───────────────────────────────────────────────────────────
    async def get(self, market_id: str) -> dict[str, Any] | None:
        """Return the stored UMSV.  Returns None when no real data exists.

        Honesty over content: if Redis is empty, we return None and let the
        endpoint render a calm "Feed unavailable" shell.  We never fabricate
        prices or signals.

        The legacy `_generate_stub` fallback is opt-in via ALLOW_STUB_FALLBACK=true
        (off by default) — used only for screenshots and UI design work.
        """
        try:
            raw = await self._redis.get(f"umsv:{market_id}")
            if raw:
                return json.loads(raw)
        except Exception:
            log.debug("UMSVStore.get(%s): Redis read failed", market_id, exc_info=True)

        # Honest-by-default: empty cache → return None.
        # ALLOW_STUB_FALLBACK is a test/dev-only escape hatch — when on, it
        # generates a deterministic stub in ALL states (tests need this).
        if os.getenv("ALLOW_STUB_FALLBACK", "false").lower() == "true":
            return self._generate_stub(market_id)
        return None

    async def get_with_session(self, market_id: str) -> dict[str, Any] | None:
        """Same as get() but adds provenance metadata.

        Adds:
          session_id          — owner of the data
          captured_at         — when it was written
          is_current_session  — True if matches today's session
          freshness           — 'live' | 'frozen' | 'stub' | None
        """
        data = await self.get(market_id)
        if data is None:
            return None

        state = MarketClock.current_state()
        stored_session = data.get("session_id")
        is_current = is_same_session(stored_session, market_id)

        if data.get("is_stub"):
            freshness = "stub"
        elif state in LIVE_FACING_STATES and is_current:
            freshness = "live"
        else:
            freshness = "frozen"

        data["freshness"] = freshness
        data["is_current_session"] = is_current
        return data

    # ── core write ──────────────────────────────────────────────────────────
    async def set(self, market_id: str, data: dict[str, Any]) -> bool:
        """Gated write.  Returns True on success, False if blocked by MarketClock.

        Writes are rejected (silently, with a log line) whenever the market is
        NOT in a writable state. This is the rule that prevents Yug from
        generating signals on weekends, holidays, or after-hours.

        CP5: successful writes also mark a tick in the feed-health monitor.
        """
        if not MarketClock.allows_signal_write():
            state = MarketClock.current_state().value
            log.warning(
                "UMSVStore.set(%s) REJECTED — market state=%s does not allow writes",
                market_id, state,
            )
            return False

        ok = await self._do_write(market_id, data, ttl=self._LIVE_TTL_SEC)
        if ok:
            try:
                from .feed_health import mark_tick
                await mark_tick(market_id)
            except Exception:
                pass   # never let monitoring break the write path
        return ok

    async def set_force(self, market_id: str, data: dict[str, Any],
                        ttl_sec: int | None = None) -> bool:
        """Bypass the session gate.  Reserved for tests and the Historian.

        DO NOT call from request-handler code paths.
        """
        return await self._do_write(market_id, data,
                                    ttl=ttl_sec or self._LIVE_TTL_SEC)

    async def freeze_current(self, market_id: str) -> bool:
        """Extend the TTL on the currently-stored signal so it survives the
        closed period (called at 15:30 by the session-boundary hook)."""
        try:
            existing_raw = await self._redis.get(f"umsv:{market_id}")
            if not existing_raw:
                return False
            existing = json.loads(existing_raw)
            existing["frozen_at"] = int(time.time())
            existing["is_frozen"] = True
            await self._redis.setex(f"umsv:{market_id}",
                                    self._FROZEN_TTL_SEC,
                                    json.dumps(existing))
            log.info("UMSVStore.freeze_current(%s) — TTL extended", market_id)
            return True
        except Exception:
            log.exception("UMSVStore.freeze_current(%s) failed", market_id)
            return False

    # ── private ─────────────────────────────────────────────────────────────
    async def _do_write(self, market_id: str, data: dict[str, Any], ttl: int) -> bool:
        # Stamp session_id + captured_at — always.
        stamped = dict(data)
        stamped.setdefault("session_id", build_session_id(market_id))
        stamped.setdefault("captured_at", int(time.time()))
        try:
            await self._redis.setex(f"umsv:{market_id}", ttl, json.dumps(stamped))
            return True
        except Exception:
            log.exception("UMSVStore write failed for %s", market_id)
            return False

    # ── dev stub (only used during LIVE-facing states) ─────────────────────
    def _generate_stub(self, market_id: str) -> dict[str, Any]:
        """Per-market stub using MBP — no hardcoded multipliers anymore."""
        from .mbp_registry import get_profile

        try:
            profile = get_profile(market_id)
        except KeyError:
            # Unknown market — return a minimal generic fallback.
            return {"market_id": market_id, "is_stub": True}

        display_name = profile.short_name
        spot_variance = random.uniform(-0.002, 0.002)
        live_spot = round(profile.spot_baseline * (1 + spot_variance), 2)

        # Rotate through states for demo (kept for first-call fallback path)
        cycle = int(time.time() / 300) % 4
        states = [
            (SignalState.BULLISH, SignalStrengthBucket.STRONG, 0.72, 0.45, 0.28),
            (SignalState.BULLISH, SignalStrengthBucket.VERY_STRONG, 0.88, 0.62, 0.18),
            (SignalState.NEUTRAL, SignalStrengthBucket.MODERATE, 0.60, 0.15, 0.32),
            (SignalState.STAND_ASIDE, SignalStrengthBucket.UNCLEAR, 0.35, 0.02, 0.72),
        ]
        state, strength, confidence, bias, instability = states[cycle]

        strength_dots = {
            SignalStrengthBucket.VERY_STRONG: 5,
            SignalStrengthBucket.STRONG: 4,
            SignalStrengthBucket.MODERATE: 3,
            SignalStrengthBucket.WEAK: 2,
            SignalStrengthBucket.UNCLEAR: 1,
        }[strength]

        # Per-market narrative — straight from the MBP, no generic pool
        bullets_rng = random.Random(market_id.__hash__() ^ cycle)
        why_bullets = profile.pick_why_bullets(state.value, bullets_rng, k=3)

        # Comfort range derived from MBP's typical daily move (not a hardcoded 0.8%)
        cr_low, cr_high = profile.comfort_range_for(live_spot)
        return {
            "market_id": market_id,
            "display_name": display_name,
            "timestamp_ms": int(time.time() * 1000),
            "signal_state": state.value,
            "signal_strength_bucket": strength.value,
            "strength_dots": strength_dots,
            "conviction_streak_days": 3,
            "spot": live_spot,
            "spot_change_pct": round(spot_variance * 100, 2),
            "comfort_range_low": cr_low,
            "comfort_range_high": cr_high,
            "why_bullets": why_bullets,
            "best_approach": BEST_APPROACH[state.value],
            "vol_regime_label": "normal",
            "data_flags": {},
            "is_stub": True,
            "session_id": build_session_id(market_id),
            "captured_at": int(time.time()),
            "mbp": {
                "exchange": profile.exchange,
                "lot_size": profile.lot_size,
                "strike_step": profile.strike_step,
                "beta_to_nifty": profile.beta_to_nifty,
                "typical_iv_pct": profile.typical_iv_pct,
                "expiry_day": profile.expiry_day,
            },
        }
