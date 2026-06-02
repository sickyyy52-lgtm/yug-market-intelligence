"""CP4: Greeks calculator — math sanity + per-market differentiation."""
from __future__ import annotations

import math

from services.yug_api.greeks import compute_greeks_snapshot
from services.yug_api.greeks.calculator import (
    _bs_call_price, _bs_put_price, _d1, _norm_cdf, _norm_pdf,
)


# ── Black-Scholes building blocks ─────────────────────────────────────────

def test_norm_cdf_at_zero_is_half():
    assert abs(_norm_cdf(0.0) - 0.5) < 1e-9


def test_norm_pdf_at_zero_is_peak():
    assert abs(_norm_pdf(0.0) - 1.0 / math.sqrt(2 * math.pi)) < 1e-9


def test_call_put_parity_at_atm():
    """For ATM (S=K), call − put = S − K*e^(−rt) → near 0 for short T at low r."""
    spot = 100.0
    strike = 100.0
    rate = 0.065
    iv = 0.20
    t = 7 / 365
    c = _bs_call_price(spot, strike, rate, iv, t)
    p = _bs_put_price(spot, strike, rate, iv, t)
    expected = spot - strike * math.exp(-rate * t)
    assert abs((c - p) - expected) < 1e-6


def test_atm_delta_near_half():
    spot = 24850.0
    strike = 24850.0
    iv = 0.14
    t = 2 / 365
    d1 = _d1(spot, strike, 0.065, iv, t)
    delta = _norm_cdf(d1)
    assert 0.50 < delta < 0.55   # slightly above 0.5 because r > 0


# ── Per-market differentiation ────────────────────────────────────────────

def test_three_markets_produce_distinct_greeks():
    nifty = compute_greeks_snapshot("NIFTY_INDEX",     24850)
    bn    = compute_greeks_snapshot("BANKNIFTY_INDEX", 52340)
    sx    = compute_greeks_snapshot("SENSEX_INDEX",    81210)

    # ATM strikes should match the strike step for each market
    assert nifty.atm_strike % 25  == 0   # NIFTY step
    assert bn.atm_strike    % 100 == 0   # BANKNIFTY step
    assert sx.atm_strike    % 100 == 0   # SENSEX step

    # Theta per day should scale meaningfully different by market premium
    # (Bank Nifty premiums are ~5x Nifty premiums)
    assert abs(bn.theta_per_day) > abs(nifty.theta_per_day) * 1.5

    # Vega is higher for higher-spot markets
    assert bn.vega > nifty.vega

    # ATM call premium scales with spot
    assert bn.atm_call_premium > nifty.atm_call_premium


def test_snapshot_carries_source_label():
    snap = compute_greeks_snapshot("NIFTY_INDEX", 24850)
    assert snap.source == "synthesized"


def test_atm_strike_is_on_grid():
    """ATM strike should round to the market's strike_step."""
    snap = compute_greeks_snapshot("NIFTY_INDEX", 24827)
    # NIFTY step = 25 → ATM should be 24825
    assert snap.atm_strike == 24825


def test_delta_call_and_put_sum_to_one():
    """Put-call delta relationship: Δ_call − Δ_put = 1 (always, for European options)."""
    snap = compute_greeks_snapshot("NIFTY_INDEX", 24850)
    assert abs(snap.delta_call - snap.delta_put - 1.0) < 0.01


def test_gamma_is_positive():
    snap = compute_greeks_snapshot("BANKNIFTY_INDEX", 52340)
    assert snap.gamma > 0


def test_theta_is_negative():
    """Theta for long options is always negative (premiums decay with time)."""
    snap = compute_greeks_snapshot("NIFTY_INDEX", 24850)
    assert snap.theta_per_day < 0


def test_dte_makes_sense():
    """Days to expiry should be between 1 and 7 (weekly expiry cycle)."""
    snap = compute_greeks_snapshot("NIFTY_INDEX", 24850)
    assert 1 <= snap.days_to_expiry <= 7


# ── Determinism ─────────────────────────────────────────────────────────

def test_same_market_same_day_produces_consistent_iv():
    """Two calls back-to-back on the same day return the same IV value."""
    s1 = compute_greeks_snapshot("NIFTY_INDEX", 24850)
    s2 = compute_greeks_snapshot("NIFTY_INDEX", 24850)
    assert s1.iv_used_pct == s2.iv_used_pct


def test_override_iv_propagates():
    """Passing iv_pct_override should be used in the math."""
    snap = compute_greeks_snapshot("NIFTY_INDEX", 24850, iv_pct_override=30.0)
    assert snap.iv_used_pct == 30.0
