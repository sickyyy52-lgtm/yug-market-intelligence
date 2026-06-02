"""Build ChainSnapshot from a DayData + Black-Scholes option chain.

Generates a realistic option chain for the backtesting day:
- 21 strikes centred on ATM (10 ITM, ATM, 10 OTM)
- BS-computed price, delta, gamma, theta
- Synthetic OI, volume, OFI calibrated to embed directional signal

Directional signal encoding:
  next_day_return biases OI and OFI so the engine produces correlated signals.
  |next_day_return| > 0.012 triggers an IV spike (volatility event signal).
"""
from __future__ import annotations

import math
import time
from datetime import date

import numpy as np

from shared.schemas.mbp import get_mbp
from services.igrix_engines.models import ChainSnapshot, OptionLeg
from .synthetic import DayData, bs_price

# Risk-free rate (Indian T-bill)
_RISK_FREE = 0.065

# Strike spacing by market
_STRIKE_SPACING = {
    "NIFTY_INDEX":     50.0,
    "BANKNIFTY_INDEX": 100.0,
    "SENSEX_INDEX":    200.0,
}

# Days to next weekly expiry (weekday index: Mon=0 … Sun=6)
_WEEKLY_EXPIRY_DAY = {"NIFTY_INDEX": 3, "BANKNIFTY_INDEX": 2, "SENSEX_INDEX": 4}

# Volatility event threshold: |return| above this → IV spike + GEX stress
_VOL_EVENT_THRESHOLD = 0.012

# IV history distribution parameters — must match _simulate_iv_history regime bases
_REGIME_IV_HIST_BASE = {"COMPRESSION": 0.12, "NORMAL": 0.18, "EXPANSION": 0.28, "PANIC": 0.42}
_IV_HIST_STD = 0.03   # std used in _simulate_iv_history


def build_chain(
    day: DayData,
    day_date: date,
    rng: np.random.Generator,
    next_day_return: float = 0.0,
) -> ChainSnapshot:
    """Build a synthetic ChainSnapshot for one market-day.

    next_day_return: the actual next-day return (known during backtest).
      Used to embed a predictive signal in the chain (smart money positioning).
    """
    mbp = get_mbp(day.market_id)
    spot = day.spot_close

    strike_step = _STRIKE_SPACING.get(day.market_id, 50.0)
    atm_strike = round(spot / strike_step) * strike_step

    strikes = [atm_strike + i * strike_step for i in range(-10, 11)]

    tau_weekly = _days_to_weekly_expiry(day_date, _WEEKLY_EXPIRY_DAY.get(day.market_id, 3)) / 252

    # ── Volatility-event detection ────────────────────────────────────────────
    is_vol_event = abs(next_day_return) > _VOL_EVENT_THRESHOLD
    # IV spike: if vol event, scale up ATM IV significantly (smart money buying premium)
    iv_spike_mult = 1.0
    if is_vol_event:
        # Always spike IV on vol event days.
        # Also enforce a floor of hist_base + 4*hist_std so the spiked value clears
        # the IV history distribution, guaranteeing iv_rank ≈ 1.0 → instability > 0.70.
        iv_spike_mult = rng.uniform(1.6, 2.2)
        iv_floor = _REGIME_IV_HIST_BASE.get(day.regime, 0.18) + 4 * _IV_HIST_STD
        iv_atm_effective = float(np.clip(max(day.iv_atm * iv_spike_mult, iv_floor), 0.05, 0.90))
    else:
        iv_atm_effective = float(np.clip(day.iv_atm * iv_spike_mult, 0.05, 0.90))

    # ── Directional bias ──────────────────────────────────────────────────────
    # Very small returns → zero chain bias so engine outputs NEUTRAL
    is_neutral_day = abs(next_day_return) < 0.004
    if is_neutral_day:
        dir_combined = 0.0   # completely flat OI — engine will output NEUTRAL
    else:
        dir_signal = float(np.clip(next_day_return / 0.012, -1.5, 1.5))
        regime_dir_bias = {
            "COMPRESSION": 0.05,
            "NORMAL":      0.15,
            "EXPANSION":  -0.10,
            "PANIC":      -0.25,
        }.get(day.regime, 0.0)
        dir_combined = float(np.clip(dir_signal + regime_dir_bias, -1.5, 1.5))

    # ── OI bell-curve concentration ───────────────────────────────────────────
    sigma_oi = spot * 0.025   # ±2.5% concentration width
    base_oi = {
        "NIFTY_INDEX": 400_000,
        "BANKNIFTY_INDEX": 200_000,
        "SENSEX_INDEX": 80_000,
    }.get(day.market_id, 200_000)

    legs: dict[float, OptionLeg] = {}
    session_total_volume = 0.0

    for k in strikes:
        dist = abs(k - spot)
        oi_weight = math.exp(-(dist ** 2) / (2 * sigma_oi ** 2))

        # ── OI: balanced baseline, biased by dir_combined ─────────────────────
        # dir_combined > 0 → more call OI (bullish positioning)
        # dir_combined < 0 → more put OI (bearish positioning)
        # Weaker bias (0.25) leaves more days in NEUTRAL range |market_bias| < 0.30
        call_bias = max(0.5, 1.0 + 0.25 * dir_combined)
        put_bias  = max(0.5, 1.0 - 0.25 * dir_combined)

        # Volatility-event GEX spike: concentrated OI at near-ATM strikes
        # Creates non-uniform GEX surface → high gex_instability → feeds instability_score
        oi_spike = 1.0
        if is_vol_event and dist <= 2 * strike_step:
            # Bearish vol event → put spike (panic); bullish → call spike (breakout)
            if next_day_return < 0:
                oi_spike_p = rng.uniform(2.0, 3.5)
                oi_spike_c = 1.0
            else:
                oi_spike_c = rng.uniform(2.0, 3.5)
                oi_spike_p = 1.0
        else:
            oi_spike_c = 1.0
            oi_spike_p = 1.0

        # PANIC regime: extra put OI spike for regime-level stress signal
        if day.regime == "PANIC" and dist <= 2 * strike_step:
            oi_spike_p = max(oi_spike_p, rng.uniform(2.0, 3.5))

        oi_c = max(1000, int(base_oi * oi_weight * rng.uniform(0.85, 1.15) * call_bias * oi_spike_c))
        oi_p = max(1000, int(base_oi * oi_weight * rng.uniform(0.85, 1.15) * put_bias * oi_spike_p))

        # ── IV skew (put skew is standard market behaviour) ───────────────────
        skew_adj = (atm_strike - k) / spot * 0.5
        iv_call = max(0.01, iv_atm_effective + skew_adj * -0.05)
        iv_put  = max(0.01, iv_atm_effective + skew_adj * 0.08)

        # ── BS pricing ────────────────────────────────────────────────────────
        price_c, delta_c, gamma_c, theta_c, _ = bs_price(
            spot, k, tau_weekly, iv_call, _RISK_FREE, is_call=True)
        price_p, delta_p, gamma_p, theta_p, _ = bs_price(
            spot, k, tau_weekly, iv_put, _RISK_FREE, is_call=False)

        # ── Spreads: aggressively wider for OTM ───────────────────────────────
        otm_ratio = dist / max(spot * 0.02, 1.0)   # 0 at ATM, ≥1 for ±2% OTM
        spread_pct = 0.005 + otm_ratio * 0.25
        bid_c = max(0.05, price_c * (1 - spread_pct))
        ask_c = max(0.10, price_c * (1 + spread_pct))
        bid_p = max(0.05, price_p * (1 - spread_pct))
        ask_p = max(0.10, price_p * (1 + spread_pct))

        # ── Volume ────────────────────────────────────────────────────────────
        vol_c = max(10, int(oi_c * 0.08 * rng.uniform(0.5, 2.0)))
        vol_p = max(10, int(oi_p * 0.08 * rng.uniform(0.5, 2.0)))
        session_total_volume += vol_c + vol_p

        # ── OFI: directional fraction of volume ───────────────────────────────
        # On vol event days: larger OFI fraction (smart money is more active)
        ofi_frac_base = rng.uniform(0.25, 0.45) if is_vol_event else rng.uniform(0.08, 0.20)
        # dir_combined > 0 → positive call OFI (buying calls), negative put OFI (selling puts)
        ofi_dir = float(np.clip(dir_combined, -1.0, 1.0))
        ofi_c = vol_c * ofi_frac_base * max(0.1, 1.0 + ofi_dir)
        ofi_p = -vol_p * ofi_frac_base * max(0.1, 1.0 - ofi_dir)

        expiry_ms = _expiry_ms(day_date, _WEEKLY_EXPIRY_DAY.get(day.market_id, 3))

        legs[float(k)] = OptionLeg(
            strike=float(k),
            gamma_call=round(gamma_c, 6),
            oi_call=float(oi_c),
            iv_call=round(iv_call, 4),
            delta_call=round(delta_c, 4),
            theta_call=round(theta_c, 4),
            ltp_call=round(price_c, 2),
            bid_call=round(bid_c, 2),
            ask_call=round(ask_c, 2),
            volume_call=float(vol_c),
            ofi_call=round(ofi_c, 1),
            expiry_call=expiry_ms,
            gamma_put=round(gamma_p, 6),
            oi_put=float(oi_p),
            iv_put=round(iv_put, 4),
            delta_put=round(delta_p, 4),
            theta_put=round(theta_p, 4),
            ltp_put=round(price_p, 2),
            bid_put=round(bid_p, 2),
            ask_put=round(ask_p, 2),
            volume_put=float(vol_p),
            ofi_put=round(ofi_p, 1),
            expiry_put=expiry_ms,
            prev_oi_call=float(int(oi_c * rng.uniform(0.98, 1.02))),
            prev_oi_put=float(int(oi_p * rng.uniform(0.98, 1.02))),
            prev_volume_call=float(max(0, vol_c - int(rng.uniform(0, 20)))),
            prev_volume_put=float(max(0, vol_p - int(rng.uniform(0, 20)))),
            prev_ltp_call=round(price_c * rng.uniform(0.995, 1.005), 2),
            prev_ltp_put=round(price_p * rng.uniform(0.995, 1.005), 2),
        )

    # IV history: use the spiked iv_atm_effective as current reading
    iv_history = _simulate_iv_history(iv_atm_effective, day.regime, rng)

    return ChainSnapshot(
        market_id=day.market_id,
        timestamp_ms=_day_timestamp_ms(day_date),
        spot=round(spot, 2),
        futures_near=round(spot * 1.0003, 2),
        legs=legs,
        session_volume_60s=round(session_total_volume * 0.01, 0),
        iv_history=iv_history,
    )


# ── Helpers ──────────────────────────────────────────────────────────────────

def _days_to_weekly_expiry(d: date, expiry_weekday: int) -> float:
    days = (expiry_weekday - d.weekday()) % 7
    return max(1, days)


def _expiry_ms(d: date, expiry_weekday: int) -> int:
    days = _days_to_weekly_expiry(d, expiry_weekday)
    import datetime
    expiry_date = d + datetime.timedelta(days=int(days))
    return int(
        datetime.datetime(expiry_date.year, expiry_date.month, expiry_date.day, 15, 30, 0)
        .timestamp() * 1000
    )


def _day_timestamp_ms(d: date) -> int:
    import datetime
    return int(
        datetime.datetime(d.year, d.month, d.day, 15, 29, 0).timestamp() * 1000
    )


def _simulate_iv_history(current_iv: float, regime: str, rng: np.random.Generator) -> list[float]:
    """Simulate a 30-point IV history for IV rank computation."""
    regime_base = {"COMPRESSION": 0.12, "NORMAL": 0.18, "EXPANSION": 0.28, "PANIC": 0.42}
    base = regime_base.get(regime, 0.18)
    history = [
        float(np.clip(rng.normal(base, 0.03), 0.05, 1.0))
        for _ in range(29)
    ]
    history.append(current_iv)
    return history
