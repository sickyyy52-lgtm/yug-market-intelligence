"""Development data seeder.

When `ENVIRONMENT=development`, this populates the UMSV store with realistic
stub data for all markets so the frontend has something to display without
needing the live Dhan engine pipeline running.

It also refreshes the data every minute (NOT every 2 seconds — we deliberately
make local dev feel calm, mirroring the Signal Stability Layer that ships to
production).

Triggered by `main.py` lifespan when ENVIRONMENT != production.
"""
from __future__ import annotations

import asyncio
import hashlib
import logging
import os
import random
import time
from datetime import datetime, timezone
from typing import Any

from .mbp_registry import all_market_ids, get_profile

log = logging.getLogger(__name__)

_APPROACH = {
    "BULLISH": "Lean long, scale slowly. The range above is the friend.",
    "BEARISH": "Lean short, but don't chase. The range below is the friend.",
    "NEUTRAL": "Range plays favoured. Avoid directional bets without confirmation.",
    "STAND_ASIDE": "Today is a sit-out. Re-read at 11:00 IST or wait for tomorrow.",
}


# ─────────────────────────────────────────────────────────────────────────────
# Per-day deterministic state — keeps "today's" feel coherent across calls.
# ─────────────────────────────────────────────────────────────────────────────

def _day_seed(market_id: str) -> int:
    """Seed derived from market + UTC date — deterministic across processes.

    We use hashlib.md5 (not Python's built-in hash) because Python randomizes
    the hash seed per process by default.  MD5 gives identical seeds across
    restarts → state stops "flipping" every time the backend reloads.
    """
    date_str = datetime.now(timezone.utc).strftime("%Y%m%d")
    digest = hashlib.md5(f"{market_id}|{date_str}".encode()).hexdigest()
    return int(digest[:12], 16)


def _pick_day_state(market_id: str) -> str:
    """One of the 4 visible states, deterministic per (market, day)."""
    rng = random.Random(_day_seed(market_id))
    # Bias the distribution: more Bullish/Neutral than Bearish/StandAside
    return rng.choices(
        ["BULLISH", "NEUTRAL", "BEARISH", "STAND_ASIDE"],
        weights=[40, 35, 18, 7],
    )[0]


def _build_umsv(market_id: str) -> dict[str, Any]:
    """Per-market UMSV built from the MBP profile + day-state.

    All identity (spot baseline, daily-move %, narrative pool, vol baseline)
    comes from the MBP.  This is what makes each index *feel* different.
    """
    profile = get_profile(market_id)
    state = _pick_day_state(market_id)
    minute_seed = _day_seed(market_id) + int(time.time() / 60)
    rng = random.Random(minute_seed)

    # Intraday drift around the day's baseline spot — direction biased by state
    drift_cap = {"BULLISH": (-0.3, 0.8), "BEARISH": (-0.8, 0.3),
                 "NEUTRAL": (-0.3, 0.3), "STAND_ASIDE": (-0.5, 0.5)}[state]
    drift_pct = rng.uniform(*drift_cap)
    spot = profile.spot_baseline * (1 + drift_pct / 100)
    spot_change_pct = drift_pct

    # Comfort-range width derived FROM THE MBP — scaled by state mood
    state_width_scale = {"BULLISH": 1.0, "BEARISH": 1.0,
                         "NEUTRAL": 0.65, "STAND_ASIDE": 1.4}[state]
    base_width = spot * (profile.typical_daily_move_pct / 100) * state_width_scale
    cr_low = round(spot - base_width)
    cr_high = round(spot + base_width)

    bucket = {"BULLISH": 4, "BEARISH": 3, "NEUTRAL": 2, "STAND_ASIDE": 1}[state]

    # Vol regime label — uses the MBP's typical IV as the reference point
    vol_label = {"BULLISH": "Calm", "BEARISH": "Choppy",
                 "NEUTRAL": "Calm", "STAND_ASIDE": "Unstable"}[state]

    # Per-market why-bullets — from the MBP's narrative pool
    bullets_rng = random.Random(_day_seed(market_id))
    why_bullets = profile.pick_why_bullets(state, bullets_rng, k=3)

    return {
        "market_id": market_id,
        "display_name": profile.display_name,
        "timestamp_ms": int(time.time() * 1000),

        "signal_state": state,
        "signal_strength_bucket": bucket,
        "strength_dots": bucket,
        "conviction_streak_days": rng.randint(1, 4),

        "spot": round(spot, 2),
        "spot_change_pct": round(spot_change_pct, 2),
        "comfort_range_low": cr_low,
        "comfort_range_high": cr_high,

        "why_bullets": why_bullets,
        "best_approach": _APPROACH[state],
        "vol_regime_label": vol_label,

        "data_flags": {"is_dev_seed": True, "stale_chain": False},
        "is_stub": True,

        # Internal-only fields (Signal Stability Layer reads these).
        # Confidence scales loosely with the day-state probability.
        "bias_confidence": round(rng.uniform(0.55, 0.85), 2),
        "instability_score": round(rng.uniform(0.05, 0.40), 2),

        # Pass per-market context so downstream consumers don't need to
        # re-derive it from the MBP (the registry is still the source of truth).
        "mbp": {
            "exchange": profile.exchange,
            "lot_size": profile.lot_size,
            "strike_step": profile.strike_step,
            "beta_to_nifty": profile.beta_to_nifty,
            "typical_iv_pct": profile.typical_iv_pct,
            "expiry_day": profile.expiry_day,
        },
    }


async def seed_once(umsv_store) -> None:
    """Populate all markets immediately — but ONLY if the market is live-facing.

    The MarketClock is the arbiter.  Outside live/calibrating/closing-hour states,
    the seeder is a no-op; the store layer would reject the write anyway, but
    we skip computing entirely to avoid noise in logs.
    """
    from .market_session import MarketClock
    from .signal_stability import apply_stability

    if not MarketClock.allows_signal_write():
        log.info("dev_seeder: skipping seed — market state=%s does not allow writes",
                 MarketClock.current_state().value)
        return

    for market_id in all_market_ids():
        raw = _build_umsv(market_id)
        stable = await apply_stability(market_id, raw)
        await umsv_store.set(market_id, stable)


async def seed_loop(umsv_store, ws_manager) -> None:
    """Background task: refresh every minute (calm by design).

    Each tick:
      1. Ask MarketClock — are we in a writable state?
      2. If yes: refresh all 3 markets through the stability layer.
      3. If no: idle.  Wake up again in 60s and re-check.
    """
    from .market_session import MarketClock
    from .signal_stability import apply_stability

    await seed_once(umsv_store)
    log.info("dev_seeder: initial seed attempted (market state=%s)",
             MarketClock.current_state().value)

    while True:
        await asyncio.sleep(60)
        try:
            if not MarketClock.allows_signal_write():
                continue  # silent — clock decides; we obey

            for market_id in all_market_ids():
                raw = _build_umsv(market_id)
                stable = await apply_stability(market_id, raw)
                ok = await umsv_store.set(market_id, stable)
                if ok:
                    try:
                        await ws_manager.broadcast(market_id, stable)
                    except Exception:
                        pass  # no clients connected — fine
        except Exception:
            log.exception("dev_seeder: refresh cycle failed")


def is_enabled() -> bool:
    """Seeder runs ONLY when explicitly enabled via DEV_SEED_UMSV=true.

    Default is OFF — so live Dhan data is never overwritten by fake stubs.
    Set DEV_SEED_UMSV=true only when you want demo data for UI screenshots.
    Production (ENVIRONMENT=production) ignores this flag entirely.
    """
    if os.getenv("ENVIRONMENT", "development") != "development":
        return False
    return os.getenv("DEV_SEED_UMSV", "false").lower() == "true"
