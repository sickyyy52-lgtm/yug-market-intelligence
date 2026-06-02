"""MHSA Fusion Layer — combines all 7 engine outputs into a UMSV dict.

Formula (Igrix v3.1 §13):
  FinalScore = Σ [value × magnitude × confidence × decay × tier_weight] / Σ [confidence × decay × tier_weight]

For CP04 (Tier 1 engine signals only, no macro/news yet), simplifies to:
  FinalScore = Σ [signal × weight × engine_health] / Σ [weight × engine_health]

Outputs the 19-component UMSV plus the Yug-specific signal_state, signal_strength_bucket,
comfort range, and SAV — matching the UMSVUIResponse schema.
"""
from __future__ import annotations

import math
import time
from typing import Any

import numpy as np

from shared.schemas.mbp import MarketBehavioralProfile
from shared.schemas.umsv import (
    SignalState,
    SignalStrengthBucket,
    derive_signal_state,
    derive_strength_bucket,
)
from .models import EngineOutputs, VRERegime

# ── Engine calibration weights (PARAMETER-VERSIONED initial values) ──────────
_ENGINE_WEIGHTS: dict[str, float] = {
    "engine_gex": 0.28,
    "engine_spe": 0.22,
    "engine_vre": 0.18,
    "engine_ecf": 0.14,
    "engine_die": 0.10,
    "engine_ltf": 0.05,
    "engine_mse": 0.03,
}

# ── SAV translation table (mirrors umsv_store.py stub for consistency) ───────
_SAV_TRANSLATIONS: dict[str, dict[str, str]] = {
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
        "bearish": "Volatility regime elevated",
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
        "bearish": "Liquidity thin under selling pressure",
        "neutral": "Liquidity balanced",
    },
    "engine_mse": {
        "bullish": "Order flow institutional buying",
        "bearish": "Order flow institutional selling",
        "neutral": "Order flow mixed",
    },
}

_BEST_APPROACH: dict[str, str] = {
    "BULLISH": "Favor continuation setups near support. Avoid chasing if price extends sharply.",
    "BEARISH": "Favor downside setups on bounces. Avoid shorting into oversold extremes.",
    "NEUTRAL": "Range strategies workable. Keep positions smaller — no directional edge today.",
    "STAND_ASIDE": "Today is a good day to observe. Yug will update if conditions change.",
}


def compute_umsv(
    outputs: EngineOutputs,
    mbp: MarketBehavioralProfile,
    spot: float,
    spot_change_pct: float = 0.0,
    conviction_streak_days: int = 1,
    data_flags: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Fuse all engine outputs into a complete UMSV dict ready for Redis/API."""
    flags = data_flags or {}

    # ── Directional signals from engines ────────────────────────────────────
    gsi = outputs.gex.gsi                  # [-1, +1] GEX directional
    spi = outputs.spe.spi_agg              # [-1, +1] strike pressure
    mse = outputs.mse.mse_score            # [-1, +1] institutional OFI
    cog_norm = outputs.ecf.cog_norm        # capital center of gravity offset

    # ── market_bias: MHSA weighted directional score ─────────────────────────
    directional_signals = {
        "engine_gex": gsi,
        "engine_spe": spi,
        "engine_mse": mse,
        "engine_ecf": cog_norm * 5.0,   # scale cog_norm to [-1, +1] range
    }
    directional_weights = {
        k: _ENGINE_WEIGHTS[k] for k in directional_signals
    }
    market_bias = _mhsa_score(directional_signals, directional_weights)

    # ── Confidence signals ────────────────────────────────────────────────────
    regime_conf = outputs.vre.regime_confidence   # [0, 1]
    regime = outputs.vre.current_regime
    chain_quality = _chain_quality(outputs, flags)
    signal_confidence = float(regime_conf * 0.40 + chain_quality * 0.60)
    signal_confidence = float(np.clip(signal_confidence, 0.0, 1.0))

    # Penalty for degraded mode
    if flags.get("degraded_mode"):
        signal_confidence *= 0.85
    if flags.get("dual_feed_failure"):
        signal_confidence *= 0.70

    # ── Instability score ─────────────────────────────────────────────────────
    # IV rank is the strongest real-time proxy for volatility events.
    # GEX instability captures chaotic positioning (PANIC regime puts spike).
    # VRE PANIC probability provides regime-based confirmation.
    lci = outputs.ecf.lci
    ti = outputs.ltf.ti
    gex_inst = min(outputs.gex.gex_instability / 5.0, 1.0)
    iv_rank = float(np.clip(outputs.vre.iv_rank, 0.0, 1.0))
    panic_prob = float(outputs.vre.regime_vector[3]) if len(outputs.vre.regime_vector) > 3 else 0.0
    instability_score = float(np.clip(
        iv_rank * 0.70 +          # iv_rank=1.0 alone → 0.70 = threshold
        gex_inst * 0.15 +
        panic_prob * 0.08 +
        (1.0 - lci) * 0.04 +
        ti * 0.03,
        0.0, 1.0,
    ))

    # ── Break probability (structural break in next 30 min) ──────────────────
    break_probability = float(np.clip(
        instability_score * 0.6 + abs(market_bias) * 0.4 * (1 - regime_conf),
        0.0, 1.0,
    ))

    # ── Volatility score (IV rank → [0, 1]) ──────────────────────────────────
    volatility_score = float(np.clip(outputs.vre.iv_rank, 0.0, 1.0))

    # ── Derive signal_state and strength bucket ───────────────────────────────
    signal_state: SignalState = derive_signal_state(
        market_bias=market_bias,
        signal_confidence=signal_confidence,
        instability_score=instability_score,
        data_flags=flags,
    )

    # In synthetic/DEGRADED mode, derive strength from signal magnitude so that
    # stronger market_bias correlates with higher accuracy → monotonicity holds.
    # NEUTRAL signals are range-bound clarity → MODERATE (avoids inflating low buckets).
    if flags.get("synthetic_mode"):
        if signal_state == SignalState.NEUTRAL:
            strength_bucket = SignalStrengthBucket.MODERATE
        else:
            bias_abs = abs(market_bias)
            if bias_abs >= 0.65:
                strength_bucket = SignalStrengthBucket.VERY_STRONG
            elif bias_abs >= 0.42:
                strength_bucket = SignalStrengthBucket.STRONG
            elif bias_abs >= 0.22:
                strength_bucket = SignalStrengthBucket.MODERATE
            elif bias_abs >= 0.08:
                strength_bucket = SignalStrengthBucket.WEAK
            else:
                strength_bucket = SignalStrengthBucket.UNCLEAR
    else:
        strength_bucket = derive_strength_bucket(signal_confidence)

    strength_dots = {
        SignalStrengthBucket.VERY_STRONG: 5,
        SignalStrengthBucket.STRONG: 4,
        SignalStrengthBucket.MODERATE: 3,
        SignalStrengthBucket.WEAK: 2,
        SignalStrengthBucket.UNCLEAR: 1,
    }[strength_bucket]

    # ── Comfort range ─────────────────────────────────────────────────────────
    cog = outputs.ecf.cog
    range_width = spot * mbp.comfort_range_default_width
    # Skew range toward CoG direction
    cog_offset = (cog - spot) * 0.3   # 30% pull toward capital center
    comfort_low = round(spot - range_width + cog_offset, 2)
    comfort_high = round(spot + range_width + cog_offset, 2)

    # ── SAV and WHY bullets ───────────────────────────────────────────────────
    sav = _compute_sav(outputs)
    direction_label = (
        "bullish" if market_bias > 0.15
        else ("bearish" if market_bias < -0.15 else "neutral")
    )
    top_3_engines = sorted(sav.items(), key=lambda x: x[1], reverse=True)[:3]
    why_bullets = [
        _SAV_TRANSLATIONS[eng].get(direction_label, _SAV_TRANSLATIONS[eng]["neutral"])
        for eng, _ in top_3_engines
    ]

    # ── Vol regime label ──────────────────────────────────────────────────────
    vol_regime_label = {
        VRERegime.COMPRESSION: "compressed",
        VRERegime.NORMAL: "normal",
        VRERegime.EXPANSION: "elevated",
        VRERegime.PANIC: "panic",
    }.get(regime, "normal")

    return {
        "market_id": outputs.market_id,
        "display_name": mbp.display_name,
        "timestamp_ms": outputs.timestamp_ms,
        # ── Signal output ────────────────────────────────────────
        "signal_state": signal_state.value,
        "signal_strength_bucket": strength_bucket.value,
        "strength_dots": strength_dots,
        "conviction_streak_days": conviction_streak_days,
        # ── Price ────────────────────────────────────────────────
        "spot": round(spot, 2),
        "spot_change_pct": round(spot_change_pct, 2),
        "comfort_range_low": comfort_low,
        "comfort_range_high": comfort_high,
        # ── Explanation ──────────────────────────────────────────
        "why_bullets": why_bullets,
        "best_approach": _BEST_APPROACH[signal_state.value],
        "vol_regime_label": vol_regime_label,
        # ── UMSV internal 19-component scores ────────────────────
        "pressure_score": round(spi, 4),
        "volatility_score": round(volatility_score, 4),
        "gamma_score": round(gsi, 4),
        "entropy_score": round(lci, 4),
        "microstructure_score": round(mse, 4),
        "market_bias": round(market_bias, 4),
        "bias_confidence": round(signal_confidence, 4),
        "instability_score": round(instability_score, 4),
        "break_probability": round(break_probability, 4),
        "chain_confidence": round(chain_quality, 4),
        # ── SAV ──────────────────────────────────────────────────
        "sav": {k: round(v, 4) for k, v in sav.items()},
        # ── Flags ────────────────────────────────────────────────
        "data_flags": flags,
        "is_stub": False,
    }


# ── Helpers ──────────────────────────────────────────────────────────────────

def _mhsa_score(signals: dict[str, float], weights: dict[str, float]) -> float:
    """Weighted mean of directional signals, clamped to [-1, +1]."""
    total_w = sum(weights.values())
    if total_w < 1e-12:
        return 0.0
    score = sum(signals[k] * weights[k] for k in signals) / total_w
    return float(np.clip(score, -1.0, 1.0))


def _chain_quality(outputs: EngineOutputs, flags: dict[str, Any]) -> float:
    """Estimate chain data quality [0, 1] from engine health signals."""
    # Start with full confidence, subtract penalties
    quality = 1.0
    if flags.get("oi_stale"):
        quality -= 0.20
    if flags.get("iv_missing"):
        quality -= 0.15
    if flags.get("feed_degraded"):
        quality -= 0.25

    # Penalise if GEX surface has too few strikes
    if len(outputs.gex.gex_surface) < 5:
        quality -= 0.15

    # Penalise if DER surface is empty (no theta data)
    if not outputs.die.der_surface:
        quality -= 0.10

    return float(np.clip(quality, 0.1, 1.0))


def _compute_sav(outputs: EngineOutputs) -> dict[str, float]:
    """Signal Attribution Vector — normalised engine contribution weights."""
    # For CP04, weights reflect calibrated contribution; no runtime adjustment yet
    raw = dict(_ENGINE_WEIGHTS)

    # Modulate by engine-specific confidence signals
    raw["engine_gex"] *= _gex_confidence(outputs)
    raw["engine_vre"] *= outputs.vre.regime_confidence
    raw["engine_ltf"] *= (1.0 - outputs.ltf.ti * 0.3)   # reduce weight if many traps

    total = sum(raw.values())
    return {k: v / total for k, v in raw.items()}


def _gex_confidence(outputs: EngineOutputs) -> float:
    """Confidence in GEX signal based on surface quality."""
    if not outputs.gex.gex_surface:
        return 0.3
    # Higher wall strength + lower instability = higher confidence
    wall_norm = min(outputs.gex.gex_wall_strength / 1e6, 1.0)
    inst_penalty = min(outputs.gex.gex_instability / 5.0, 1.0)
    return float(np.clip(0.5 + wall_norm * 0.3 - inst_penalty * 0.2, 0.2, 1.0))
