"""
Market Behavioral Profile (MBP) Registry — Igrix v3.0
The ONLY place where market-specific knowledge lives.
Engines NEVER hardcode any market parameter — they query MBP by market_id.
"""
from __future__ import annotations

from enum import Enum
from typing import Any

from pydantic import BaseModel, ConfigDict


class LiquidityTier(str, Enum):
    TIER_1 = "TIER_1"   # highly liquid — NIFTY, BANKNIFTY
    TIER_2 = "TIER_2"   # liquid — SENSEX, major stocks
    TIER_3 = "TIER_3"   # moderate liquidity


class VolatilityRegime(str, Enum):
    COMPRESSION = "COMPRESSION"
    NORMAL = "NORMAL"
    EXPANSION = "EXPANSION"
    PANIC = "PANIC"


class MarketBehavioralProfile(BaseModel):
    model_config = ConfigDict(frozen=True)

    market_id: str                  # e.g. "NIFTY_INDEX"
    display_name: str               # e.g. "NIFTY"
    underlying_symbol: str          # e.g. "NIFTY50"
    exchange: str                   # NSE | BSE
    currency: str                   # INR | USD
    lot_size: int
    tick_size: float
    atm_band_width: float           # strikes within this of spot are ATM
    liquidity_tier: LiquidityTier
    session_open_utc: str           # "03:45" (9:15 IST = 03:45 UTC)
    session_close_utc: str          # "10:00" (3:30 IST = 10:00 UTC)
    weekly_expiry_day: int          # 3 = Thursday for NIFTY
    monthly_expiry_week: int        # last Thursday
    timezone: str                   # "Asia/Kolkata"

    # ── Engine calibration parameters (parameter-versioned) ─────────────────
    gex_surface_strikes: int        # number of strikes for GEX surface
    atm_band_pct: float             # ATM band as fraction of spot (e.g. 0.01 = ±1%)
    spe_weights: dict[str, float]   # w1..w5 for SPE calculation
    ecf_entropy_bins: int           # bins for ECF entropy calculation
    mse_sensitivity: float          # tanh scale factor for MSE
    vre_iv_window_min: int          # rolling window for IV percentile
    mhsa_half_life_min: int         # MHSA exponential decay half-life
    correlation_min_confidence: float  # min ρ confidence for CVG

    # ── Display / UX ─────────────────────────────────────────────────────────
    comfort_range_default_width: float   # default ± % for comfort range
    index_precision: int                  # decimal places for display (0 for NIFTY)


# ── Pre-seeded MBP entries for India markets ────────────────────────────────

NIFTY_MBP = MarketBehavioralProfile(
    market_id="NIFTY_INDEX",
    display_name="NIFTY",
    underlying_symbol="NIFTY50",
    exchange="NSE",
    currency="INR",
    lot_size=75,
    tick_size=0.05,
    atm_band_width=200.0,
    liquidity_tier=LiquidityTier.TIER_1,
    session_open_utc="03:45",
    session_close_utc="10:00",
    weekly_expiry_day=3,
    monthly_expiry_week=-1,
    timezone="Asia/Kolkata",
    gex_surface_strikes=20,
    atm_band_pct=0.01,
    spe_weights={"w1": 0.35, "w2": 0.25, "w3": 0.20, "w4": 0.12, "w5": 0.08},
    ecf_entropy_bins=10,
    mse_sensitivity=3.0,
    vre_iv_window_min=1440,
    mhsa_half_life_min=5,
    correlation_min_confidence=0.65,
    comfort_range_default_width=0.008,
    index_precision=0,
)

BANKNIFTY_MBP = MarketBehavioralProfile(
    market_id="BANKNIFTY_INDEX",
    display_name="BANKNIFTY",
    underlying_symbol="BANKNIFTY",
    exchange="NSE",
    currency="INR",
    lot_size=30,
    tick_size=0.05,
    atm_band_width=400.0,
    liquidity_tier=LiquidityTier.TIER_1,
    session_open_utc="03:45",
    session_close_utc="10:00",
    weekly_expiry_day=2,   # Wednesday for BANKNIFTY
    monthly_expiry_week=-1,
    timezone="Asia/Kolkata",
    gex_surface_strikes=20,
    atm_band_pct=0.01,
    spe_weights={"w1": 0.35, "w2": 0.25, "w3": 0.20, "w4": 0.12, "w5": 0.08},
    ecf_entropy_bins=10,
    mse_sensitivity=3.0,
    vre_iv_window_min=1440,
    mhsa_half_life_min=5,
    correlation_min_confidence=0.65,
    comfort_range_default_width=0.010,
    index_precision=0,
)

SENSEX_MBP = MarketBehavioralProfile(
    market_id="SENSEX_INDEX",
    display_name="SENSEX",
    underlying_symbol="SENSEX",
    exchange="BSE",
    currency="INR",
    lot_size=10,
    tick_size=0.05,
    atm_band_width=500.0,
    liquidity_tier=LiquidityTier.TIER_2,
    session_open_utc="03:45",
    session_close_utc="10:00",
    weekly_expiry_day=4,   # Friday for SENSEX
    monthly_expiry_week=-1,
    timezone="Asia/Kolkata",
    gex_surface_strikes=15,
    atm_band_pct=0.01,
    spe_weights={"w1": 0.35, "w2": 0.25, "w3": 0.20, "w4": 0.12, "w5": 0.08},
    ecf_entropy_bins=10,
    mse_sensitivity=3.0,
    vre_iv_window_min=1440,
    mhsa_half_life_min=5,
    correlation_min_confidence=0.65,
    comfort_range_default_width=0.012,
    index_precision=0,
)

# Registry: market_id → MBP
MBP_REGISTRY: dict[str, MarketBehavioralProfile] = {
    "NIFTY_INDEX": NIFTY_MBP,
    "BANKNIFTY_INDEX": BANKNIFTY_MBP,
    "SENSEX_INDEX": SENSEX_MBP,
}


def get_mbp(market_id: str) -> MarketBehavioralProfile:
    if market_id not in MBP_REGISTRY:
        raise KeyError(f"Unknown market_id '{market_id}'. Register in MBP_REGISTRY first.")
    return MBP_REGISTRY[market_id]
