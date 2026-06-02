"""
Unified Market Signal Vector (UMSV) — Igrix v3.0
19-component output from the fusion layer.
Includes new Yug-specific fields: signal_state, signal_strength_bucket, comfort_range.
"""
from __future__ import annotations

from enum import Enum
from typing import Any

from pydantic import BaseModel, ConfigDict


class SignalState(str, Enum):
    BULLISH = "BULLISH"
    BEARISH = "BEARISH"
    NEUTRAL = "NEUTRAL"
    STAND_ASIDE = "STAND_ASIDE"


class SignalStrengthBucket(str, Enum):
    VERY_STRONG = "VERY_STRONG"   # signal_confidence >= 0.85
    STRONG = "STRONG"              # >= 0.70
    MODERATE = "MODERATE"          # >= 0.55
    WEAK = "WEAK"                  # >= 0.40
    UNCLEAR = "UNCLEAR"            # < 0.40


class VolRegime(str, Enum):
    COMPRESSION = "COMPRESSION"
    NORMAL = "NORMAL"
    EXPANSION = "EXPANSION"
    PANIC = "PANIC"


class UMSV(BaseModel):
    model_config = ConfigDict(frozen=False)

    # ── Core signal ──────────────────────────────────────────────────────────
    market_id: str
    timestamp_ms: int
    market_bias: float          # continuous [-1, 1], positive = bullish
    signal_confidence: float    # [0, 1] internal quality/convergence
    instability_score: float    # [0, 1] regime instability
    volatility_score: float     # [0, 1] normalized volatility
    vol_regime: VolRegime
    break_probability: float    # [0, 1] structural break likelihood
    phase_position: float       # market cycle position

    # ── Yug discrete outputs (derived in fusion layer) ───────────────────────
    signal_state: SignalState
    signal_strength_bucket: SignalStrengthBucket
    comfort_range_low: float
    comfort_range_high: float

    # ── Engine component scores ──────────────────────────────────────────────
    gex_score: float
    vre_score: float
    spe_score: float
    die_score: float
    ltf_score: float
    ecf_score: float
    mse_score: float

    # ── Signal Attribution Vector (SAV) ─────────────────────────────────────
    sav: dict[str, float]       # engine_id → contribution fraction (sums to 1)

    # ── Chain confidence ─────────────────────────────────────────────────────
    chain_confidence: float     # [0, 1] quality of the options chain data

    # ── Data flags ───────────────────────────────────────────────────────────
    data_flags: dict[str, Any]

    # ── Parameter version ────────────────────────────────────────────────────
    param_version: str = "v3.0.0"


def derive_signal_state(
    market_bias: float,
    signal_confidence: float,
    instability_score: float,
    data_flags: dict[str, Any],
) -> SignalState:
    """Threshold-based derivation from UMSV floats → discrete 4-state enum."""
    if (
        signal_confidence < 0.55
        or instability_score > 0.70
        or data_flags.get("DEGRADED_MODE")
    ):
        return SignalState.STAND_ASIDE
    if market_bias > 0.30 and signal_confidence >= 0.55:
        return SignalState.BULLISH
    if market_bias < -0.30 and signal_confidence >= 0.55:
        return SignalState.BEARISH
    return SignalState.NEUTRAL


def derive_strength_bucket(signal_confidence: float) -> SignalStrengthBucket:
    if signal_confidence >= 0.85:
        return SignalStrengthBucket.VERY_STRONG
    if signal_confidence >= 0.70:
        return SignalStrengthBucket.STRONG
    if signal_confidence >= 0.55:
        return SignalStrengthBucket.MODERATE
    if signal_confidence >= 0.40:
        return SignalStrengthBucket.WEAK
    return SignalStrengthBucket.UNCLEAR


# ── UI-friendly response model ───────────────────────────────────────────────

class UMSVUIResponse(BaseModel):
    """Simplified UMSV shape sent to the Yug frontend via WebSocket / REST."""
    market_id: str
    display_name: str           # NIFTY | BANKNIFTY | SENSEX
    timestamp_ms: int

    signal_state: SignalState
    signal_strength_bucket: SignalStrengthBucket
    strength_dots: int          # 1-5 for dot display
    conviction_streak_days: int

    spot: float
    spot_change_pct: float
    comfort_range_low: float
    comfort_range_high: float

    why_bullets: list[str]      # exactly 3 plain-language bullets
    best_approach: str

    vol_regime_label: str       # "calm" | "normal" | "building" | "chaotic"
    data_flags: dict[str, Any]

    @classmethod
    def from_umsv(
        cls,
        umsv: UMSV,
        display_name: str,
        spot: float,
        spot_change_pct: float,
        why_bullets: list[str],
        best_approach: str,
        conviction_streak_days: int = 1,
    ) -> "UMSVUIResponse":
        dots_map = {
            SignalStrengthBucket.VERY_STRONG: 5,
            SignalStrengthBucket.STRONG: 4,
            SignalStrengthBucket.MODERATE: 3,
            SignalStrengthBucket.WEAK: 2,
            SignalStrengthBucket.UNCLEAR: 1,
        }
        regime_labels = {
            VolRegime.COMPRESSION: "calm",
            VolRegime.NORMAL: "normal",
            VolRegime.EXPANSION: "building",
            VolRegime.PANIC: "chaotic",
        }
        return cls(
            market_id=umsv.market_id,
            display_name=display_name,
            timestamp_ms=umsv.timestamp_ms,
            signal_state=umsv.signal_state,
            signal_strength_bucket=umsv.signal_strength_bucket,
            strength_dots=dots_map[umsv.signal_strength_bucket],
            conviction_streak_days=conviction_streak_days,
            spot=spot,
            spot_change_pct=spot_change_pct,
            comfort_range_low=umsv.comfort_range_low,
            comfort_range_high=umsv.comfort_range_high,
            why_bullets=why_bullets[:3],
            best_approach=best_approach,
            vol_regime_label=regime_labels[umsv.vol_regime],
            data_flags=umsv.data_flags,
        )
