"""Synthetic market data generator — 5-year regime-aware simulation.

Generates realistic NIFTY/BANKNIFTY/SENSEX price paths using a 4-state
Markov regime-switching model (matching VRE states) with Black-Scholes
option pricing for each trading day.

Market parameters are seeded so results are reproducible.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Iterator

import numpy as np
from scipy.stats import norm  # type: ignore[import]

# ── Regime parameters ─────────────────────────────────────────────────────────
# (daily_drift, daily_vol, iv_centre, iv_std)
_REGIME_PARAMS = {
    "COMPRESSION": (0.00025,  0.0055, 0.12, 0.015),
    "NORMAL":      (0.00040,  0.0095, 0.18, 0.025),
    "EXPANSION":   (-0.00015, 0.0165, 0.28, 0.040),
    "PANIC":       (-0.00200, 0.0280, 0.42, 0.070),
}

_REGIME_NAMES = ["COMPRESSION", "NORMAL", "EXPANSION", "PANIC"]

# Transition matrix (daily — derived from VRE's intraday matrix)
_DAILY_TRANSITION = np.array([
    [0.92, 0.06, 0.015, 0.005],   # COMPRESSION
    [0.06, 0.86, 0.07,  0.01 ],   # NORMAL
    [0.04, 0.12, 0.80,  0.04 ],   # EXPANSION
    [0.02, 0.08, 0.18,  0.72 ],   # PANIC
])

# ── Historical regime biases by year (makes 2020 stressful, 2021 bullish, etc.)
_YEAR_REGIME_BIAS: dict[int, np.ndarray] = {
    2020: np.array([0.05, 0.20, 0.40, 0.35]),   # COVID — more EXPANSION/PANIC
    2021: np.array([0.35, 0.50, 0.12, 0.03]),   # Bull — mostly COMPRESSION/NORMAL
    2022: np.array([0.15, 0.45, 0.32, 0.08]),   # Rate cycle — elevated
    2023: np.array([0.25, 0.50, 0.22, 0.03]),   # Choppy
    2024: np.array([0.30, 0.48, 0.18, 0.04]),   # Election bull
}

# Market base prices (Jan 2020 start)
_BASE_SPOT: dict[str, float] = {
    "NIFTY_INDEX":    12000.0,
    "BANKNIFTY_INDEX": 32000.0,
    "SENSEX_INDEX":   41000.0,
}

# Indian trading calendar: Mon–Fri, excluding key holidays
_TRADING_DAYS_PER_YEAR = 252


@dataclass
class DayData:
    """Single trading day snapshot for one market."""
    market_id: str
    date: date
    regime: str           # COMPRESSION | NORMAL | EXPANSION | PANIC
    spot_open: float
    spot_high: float
    spot_low: float
    spot_close: float
    spot_prev_close: float
    iv_atm: float         # ATM implied volatility
    daily_return: float   # (close - prev_close) / prev_close
    next_day_return: float = 0.0   # filled after next day is generated
    next_close: float = 0.0


@dataclass
class HistoricalSimulation:
    """Complete 5-year simulation for one market."""
    market_id: str
    days: list[DayData] = field(default_factory=list)


def generate_simulation(
    market_id: str,
    start: date = date(2020, 1, 1),
    end: date = date(2024, 12, 31),
    seed: int | None = None,
) -> HistoricalSimulation:
    """Generate full price path + regime sequence for one market."""
    rng = np.random.default_rng(seed if seed is not None else hash(market_id) % (2**31))

    trading_days = list(_trading_day_range(start, end))
    sim = HistoricalSimulation(market_id=market_id)

    base_spot = _BASE_SPOT.get(market_id, 24000.0)
    spot = base_spot

    # Initial regime — start in NORMAL
    regime_idx = 1
    prev_close = spot

    for i, d in enumerate(trading_days):
        year = d.year
        regime_name = _REGIME_NAMES[regime_idx]
        daily_drift, daily_vol, iv_centre, iv_std = _REGIME_PARAMS[regime_name]

        # Annual drift bias toward long-run returns (~12% p.a. for NIFTY)
        drift = daily_drift + 0.00048   # ~12% p.a.

        # Price path within the day (4 ticks: open, high, low, close)
        intraday_noise = rng.normal(0, daily_vol / 2, size=4)
        open_px = prev_close * (1 + intraday_noise[0] * 0.3)
        high_px = max(open_px, prev_close) * (1 + abs(intraday_noise[1]) * 0.6)
        low_px = min(open_px, prev_close) * (1 - abs(intraday_noise[2]) * 0.6)
        daily_move = rng.normal(drift, daily_vol)
        close_px = prev_close * (1 + daily_move)
        close_px = max(close_px, low_px * 0.99)
        close_px = min(close_px, high_px * 1.01)

        # ATM IV with mean-reversion around regime centre
        iv_noise = rng.normal(0, iv_std * 0.3)
        if i == 0:
            iv_atm = iv_centre
        else:
            prev_iv = sim.days[-1].iv_atm
            iv_atm = prev_iv * 0.85 + iv_centre * 0.15 + iv_noise
        iv_atm = float(np.clip(iv_atm, 0.05, 1.50))

        day = DayData(
            market_id=market_id,
            date=d,
            regime=regime_name,
            spot_open=round(open_px, 2),
            spot_high=round(high_px, 2),
            spot_low=round(low_px, 2),
            spot_close=round(close_px, 2),
            spot_prev_close=round(prev_close, 2),
            iv_atm=round(iv_atm, 4),
            daily_return=round(daily_move, 6),
        )
        sim.days.append(day)
        prev_close = close_px

        # Transition regime for next day
        year_bias = _YEAR_REGIME_BIAS.get(year, np.array([0.25, 0.50, 0.20, 0.05]))
        # Blend transition matrix with year bias (80/20 split)
        transition_row = _DAILY_TRANSITION[regime_idx]
        blended = 0.80 * transition_row + 0.20 * year_bias
        blended /= blended.sum()
        regime_idx = int(rng.choice(4, p=blended))

    # Fill next_day_return and next_close for each day
    for i, day in enumerate(sim.days[:-1]):
        nxt = sim.days[i + 1]
        day.next_day_return = nxt.daily_return
        day.next_close = nxt.spot_close

    return sim


# ── Black-Scholes option pricing ─────────────────────────────────────────────

def bs_price(
    spot: float,
    strike: float,
    tau: float,       # time to expiry in years
    iv: float,        # implied volatility (annualised)
    r: float = 0.065, # risk-free rate (Indian Tbill ~6.5%)
    is_call: bool = True,
) -> tuple[float, float, float, float, float]:
    """Return (price, delta, gamma, theta, vega) for call or put."""
    if tau <= 0 or iv <= 0 or spot <= 0 or strike <= 0:
        return 0.0, 0.0, 0.0, 0.0, 0.0

    sqrt_t = math.sqrt(tau)
    d1 = (math.log(spot / strike) + (r + 0.5 * iv * iv) * tau) / (iv * sqrt_t)
    d2 = d1 - iv * sqrt_t

    nd1 = float(norm.cdf(d1))
    nd2 = float(norm.cdf(d2))
    nd1_neg = 1.0 - nd1
    nd2_neg = 1.0 - nd2
    phi_d1 = float(norm.pdf(d1))
    df = math.exp(-r * tau)

    if is_call:
        price = spot * nd1 - strike * df * nd2
        delta = nd1
    else:
        price = strike * df * nd2_neg - spot * nd1_neg
        delta = nd1 - 1.0

    gamma = phi_d1 / (spot * iv * sqrt_t)
    theta = (
        -(spot * phi_d1 * iv) / (2 * sqrt_t)
        + (-r * strike * df * nd2 if is_call else r * strike * df * nd2_neg)
    ) / 252   # daily theta
    vega = spot * phi_d1 * sqrt_t / 100   # per 1% IV change

    return (
        max(price, 0.0),
        float(np.clip(delta, -1.0, 1.0)),
        max(gamma, 0.0),
        min(theta, 0.0),   # theta is always negative
        max(vega, 0.0),
    )


# ── Trading calendar ──────────────────────────────────────────────────────────

def _trading_day_range(start: date, end: date) -> Iterator[date]:
    """Yield Mon–Fri dates, excluding major Indian market holidays."""
    # Key Indian market holidays (sample — not exhaustive)
    _HOLIDAYS = {
        date(2020, 3, 10), date(2020, 4, 2), date(2020, 4, 6), date(2020, 4, 14),
        date(2021, 1, 26), date(2021, 3, 11), date(2021, 3, 29), date(2021, 4, 14),
        date(2022, 1, 26), date(2022, 3, 1),  date(2022, 4, 14), date(2022, 4, 15),
        date(2023, 1, 26), date(2023, 3, 8),  date(2023, 3, 30), date(2023, 4, 4),
        date(2024, 1, 26), date(2024, 3, 25), date(2024, 4, 14), date(2024, 4, 17),
    }
    current = start
    while current <= end:
        if current.weekday() < 5 and current not in _HOLIDAYS:
            yield current
        current += timedelta(days=1)
