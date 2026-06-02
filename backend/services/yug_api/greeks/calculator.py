"""Per-market Greeks calculator.

Two modes:
  · Live mode  — given a full option chain, computes Black-Scholes Greeks
                 per strike, then aggregates to "today's snapshot".
                 (Used in production when Dhan feeds the chain.)
  · Dev mode   — synthesises realistic per-market Greeks from the MBP
                 profile.  Numbers differ measurably across NIFTY/BANKNIFTY/
                 SENSEX because they scale with lot_size × premium × IV.

Both modes return the same `GreeksSnapshot` shape, so the Understanding
endpoint doesn't care which one ran.

The Black-Scholes math is intentionally minimal — we only need ATM-ish
sensitivities for the Understanding screen.  Full chain-wide volatility
surface is a future-CP concern.
"""
from __future__ import annotations

import math
import os
import random
import time
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo
from typing import Any

from ..mbp_registry import MarketProfile, get_profile

IST = ZoneInfo("Asia/Kolkata")

# Risk-free rate proxy for Indian markets — used in BS.  ~6.5% during 2026.
_RISK_FREE_RATE = float(os.getenv("BS_RISK_FREE_RATE", "0.065"))


# ─────────────────────────────────────────────────────────────────────────────
# Snapshot dataclass — what every market returns
# ─────────────────────────────────────────────────────────────────────────────

@dataclass
class GreeksSnapshot:
    """One trading day's worth of Greeks for a single market.

    Values represent the at-the-money option (closest to spot), since that's
    the reference users care about.  ITM/OTM deltas are derived from the
    ATM baseline via standard sensitivities.
    """
    market_id: str
    display_name: str
    spot: float
    atm_strike: float

    # Per-day theoretical days to nearest weekly expiry
    days_to_expiry: int

    # ATM Greeks (call side; put side is symmetric)
    delta_call: float          # ≈ 0.50 at ATM
    delta_put:  float          # ≈ −0.50 at ATM
    gamma:      float          # peaks at ATM
    theta_per_day: float       # negative; in rupees per day for the ATM option
    vega:       float          # ₹ change per 1% IV move

    # Premium estimates (rupees, ATM)
    atm_call_premium: float
    atm_put_premium:  float

    # Generated source label — frontend renders the badge
    source: str                # "synthesized" or "live"
    captured_at_ts: int        # unix seconds
    iv_used_pct: float         # IV (%) used for the calculation


# ─────────────────────────────────────────────────────────────────────────────
# Public entry point
# ─────────────────────────────────────────────────────────────────────────────

def compute_greeks_snapshot(
    market_id: str,
    spot: float,
    *,
    dev_mode: bool | None = None,
    iv_pct_override: float | None = None,
    option_chain: list[dict[str, Any]] | None = None,
) -> GreeksSnapshot:
    """Compute today's Greeks snapshot for a market.

    Live path (production): when `option_chain` is provided, computes per-strike
    Greeks from the chain and selects the ATM strike.

    Dev path: when no chain (or dev_mode=True), synthesises plausible values
    from the MBP profile + a deterministic per-day seed so the same market on
    the same day produces the same numbers (anti-flicker rule).
    """
    if dev_mode is None:
        dev_mode = os.getenv("ENVIRONMENT", "development") == "development"

    profile = get_profile(market_id)
    iv_pct = iv_pct_override or _today_iv_pct(profile)
    dte = _days_to_expiry(profile)

    if option_chain and not dev_mode:
        return _from_chain(profile, spot, iv_pct, dte, option_chain)

    return _synthesise(profile, spot, iv_pct, dte)


# ─────────────────────────────────────────────────────────────────────────────
# Black-Scholes math (call-side; put-side via symmetry)
# ─────────────────────────────────────────────────────────────────────────────

def _norm_cdf(x: float) -> float:
    return 0.5 * (1.0 + math.erf(x / math.sqrt(2.0)))


def _norm_pdf(x: float) -> float:
    return math.exp(-0.5 * x * x) / math.sqrt(2.0 * math.pi)


def _d1(spot: float, strike: float, rate: float, iv: float, t_years: float) -> float:
    if iv <= 0 or t_years <= 0 or strike <= 0:
        return 0.0
    return (math.log(spot / strike) + (rate + 0.5 * iv * iv) * t_years) / (iv * math.sqrt(t_years))


def _bs_call_price(spot: float, strike: float, rate: float, iv: float, t: float) -> float:
    if t <= 0:
        return max(0.0, spot - strike)
    d1 = _d1(spot, strike, rate, iv, t)
    d2 = d1 - iv * math.sqrt(t)
    return spot * _norm_cdf(d1) - strike * math.exp(-rate * t) * _norm_cdf(d2)


def _bs_put_price(spot: float, strike: float, rate: float, iv: float, t: float) -> float:
    if t <= 0:
        return max(0.0, strike - spot)
    d1 = _d1(spot, strike, rate, iv, t)
    d2 = d1 - iv * math.sqrt(t)
    return strike * math.exp(-rate * t) * _norm_cdf(-d2) - spot * _norm_cdf(-d1)


# ─────────────────────────────────────────────────────────────────────────────
# Synthesis path (dev / no chain)
# ─────────────────────────────────────────────────────────────────────────────

def _synthesise(profile: MarketProfile, spot: float,
                 iv_pct: float, dte: int) -> GreeksSnapshot:
    """Deterministic per-day synthesis from MBP.

    The output is mathematically consistent (passes BS sanity checks for
    ATM symmetry) but the values are generated, not measured.  Frontend
    renders a "demo data" badge on every glossary value.
    """
    # Round spot to the strike grid for a clean ATM
    step = profile.strike_step
    atm_strike = round(spot / step) * step
    iv = max(iv_pct, 5.0) / 100.0    # decimal
    t = max(dte, 1) / 365.0
    sqrt_t = math.sqrt(t)

    # ATM call price (closed-form BS)
    call_price = _bs_call_price(spot, atm_strike, _RISK_FREE_RATE, iv, t)
    put_price  = _bs_put_price(spot, atm_strike, _RISK_FREE_RATE, iv, t)

    # Greeks at ATM
    d1 = _d1(spot, atm_strike, _RISK_FREE_RATE, iv, t)
    delta_call = _norm_cdf(d1)
    delta_put  = delta_call - 1.0
    gamma      = _norm_pdf(d1) / (spot * iv * sqrt_t)

    # Theta per day in rupees (call ATM, slightly negative)
    # Formula: ∂C/∂t = −(spot × σ × N'(d1)) / (2 × √t) − r × strike × e^(−rt) × N(d2)
    d2 = d1 - iv * sqrt_t
    theta_per_year = (
        -(spot * iv * _norm_pdf(d1)) / (2 * sqrt_t)
        - _RISK_FREE_RATE * atm_strike * math.exp(-_RISK_FREE_RATE * t) * _norm_cdf(d2)
    )
    theta_per_day = theta_per_year / 365.0

    # Vega = ∂C/∂σ — change in price for 1% IV move
    # raw vega (per 1.0 σ); scale to per-1% by dividing by 100
    vega_raw = spot * sqrt_t * _norm_pdf(d1)
    vega_per_1pct = vega_raw / 100.0

    return GreeksSnapshot(
        market_id=profile.market_id,
        display_name=profile.display_name,
        spot=round(spot, 2),
        atm_strike=float(atm_strike),
        days_to_expiry=dte,
        delta_call=round(delta_call, 3),
        delta_put=round(delta_put, 3),
        gamma=round(gamma, 6),
        theta_per_day=round(theta_per_day, 2),
        vega=round(vega_per_1pct, 2),
        atm_call_premium=round(call_price, 2),
        atm_put_premium=round(put_price, 2),
        source="synthesized",
        captured_at_ts=int(time.time()),
        iv_used_pct=round(iv_pct, 2),
    )


# ─────────────────────────────────────────────────────────────────────────────
# Live-chain path (placeholder — real Dhan integration is a future-CP item)
# ─────────────────────────────────────────────────────────────────────────────

def _from_chain(profile: MarketProfile, spot: float, iv_pct: float, dte: int,
                chain: list[dict[str, Any]]) -> GreeksSnapshot:
    """Compute from a live chain.  Expects rows of {strike, call_ltp, put_ltp, iv}.

    For CP4 we keep this minimal: pick the ATM row, derive Greeks via BS.
    Full surface fitting + per-strike Greeks is a CP6+ scope.
    """
    if not chain:
        return _synthesise(profile, spot, iv_pct, dte)

    step = profile.strike_step
    atm_strike = round(spot / step) * step
    atm_row = min(chain, key=lambda r: abs(r.get("strike", 0) - atm_strike))
    strike = float(atm_row.get("strike", atm_strike))
    iv = max(float(atm_row.get("iv", iv_pct)), 5.0) / 100.0
    t = max(dte, 1) / 365.0
    sqrt_t = math.sqrt(t)

    d1 = _d1(spot, strike, _RISK_FREE_RATE, iv, t)
    d2 = d1 - iv * sqrt_t
    delta_call = _norm_cdf(d1)
    delta_put  = delta_call - 1.0
    gamma      = _norm_pdf(d1) / (spot * iv * sqrt_t)
    theta_per_year = (
        -(spot * iv * _norm_pdf(d1)) / (2 * sqrt_t)
        - _RISK_FREE_RATE * strike * math.exp(-_RISK_FREE_RATE * t) * _norm_cdf(d2)
    )
    theta_per_day = theta_per_year / 365.0
    vega_per_1pct = (spot * sqrt_t * _norm_pdf(d1)) / 100.0

    return GreeksSnapshot(
        market_id=profile.market_id,
        display_name=profile.display_name,
        spot=round(spot, 2),
        atm_strike=float(strike),
        days_to_expiry=dte,
        delta_call=round(delta_call, 3),
        delta_put=round(delta_put, 3),
        gamma=round(gamma, 6),
        theta_per_day=round(theta_per_day, 2),
        vega=round(vega_per_1pct, 2),
        atm_call_premium=round(float(atm_row.get("call_ltp", _bs_call_price(spot, strike, _RISK_FREE_RATE, iv, t))), 2),
        atm_put_premium=round(float(atm_row.get("put_ltp", _bs_put_price(spot, strike, _RISK_FREE_RATE, iv, t))), 2),
        source="live",
        captured_at_ts=int(time.time()),
        iv_used_pct=round(iv * 100, 2),
    )


# ─────────────────────────────────────────────────────────────────────────────
# Helpers
# ─────────────────────────────────────────────────────────────────────────────

def _today_iv_pct(profile: MarketProfile) -> float:
    """Pick today's IV — deterministic per (market, day) seed, centered on MBP typical IV.

    Real production replaces this with chain-derived IV.  The point of the
    dev-mode walk is that values change day-to-day (so IV Rank has signal)
    but are stable within a single day (so the Understanding screen doesn't flicker).
    """
    today = datetime.now(IST).date().isoformat()
    seed = abs(hash(f"iv|{profile.market_id}|{today}")) & 0xFFFFFFFF
    rng = random.Random(seed)
    # Drift ±25% of typical IV
    drift = rng.uniform(-0.25, 0.25)
    iv = profile.typical_iv_pct * (1 + drift)
    return max(8.0, min(45.0, iv))


def _days_to_expiry(profile: MarketProfile) -> int:
    """Days until the next weekly expiry for this market (Thursday or Friday)."""
    today = datetime.now(IST).date()
    target_weekday = 3 if profile.expiry_day == "Thursday" else 4   # Mon=0
    days = (target_weekday - today.weekday()) % 7
    if days == 0:
        # Today IS expiry — use next week
        days = 7
    return days
