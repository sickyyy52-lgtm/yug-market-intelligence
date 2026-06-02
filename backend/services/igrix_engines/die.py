"""DIE Engine — Decay Intelligence Engine (Layer L4, parallel tier).

Formula (Igrix v3.1 §10):
  DER(K̂) = Θ_realized / Θ_theoretical
  urgency(τ) = exp(-τ × 10),  τ in years
  DER_chain = Σ[DER(K̂) × P̂(K̂) × urgency] / Σ[P̂(K̂) × urgency]
  abnormal threshold: |DER - 1.0| > 0.3
"""
from __future__ import annotations

import math

import numpy as np

from shared.schemas.mbp import MarketBehavioralProfile
from .models import ChainSnapshot, DIEOutput

_SECONDS_PER_YEAR = 252 * 6.25 * 3600   # trading seconds in a year (Indian market)
_ABNORMAL_THRESHOLD = 0.3


def compute_die(chain: ChainSnapshot, mbp: MarketBehavioralProfile) -> DIEOutput:
    sigma = chain.sigma_for_proximity(mbp.atm_band_pct)
    now_ms = chain.timestamp_ms

    der_surface: dict[float, float] = {}
    urgency_map: dict[float, float] = {}
    pos_weights: dict[float, float] = {}

    for strike, leg in chain.legs.items():
        expiry_ms = leg.expiry
        if expiry_ms is None or expiry_ms <= now_ms:
            continue   # skip expired or unknown

        # τ = time to expiry in years
        tau = (expiry_ms - now_ms) / 1000 / _SECONDS_PER_YEAR
        tau = max(tau, 1e-6)
        urgency = math.exp(-tau * 10.0)

        # Θ_realized: actual price decay over last tick (combined calls + puts)
        theta_r_call = _realized_theta(leg.ltp_call, leg.prev_ltp_call)
        theta_r_put = _realized_theta(leg.ltp_put, leg.prev_ltp_put)
        theta_r = (theta_r_call + theta_r_put) / 2

        # Θ_theoretical: Black-Scholes theta (from NormalizedTick, already computed)
        theta_t_call = abs(leg.theta_call) if leg.theta_call < 0 else 0.0
        theta_t_put = abs(leg.theta_put) if leg.theta_put < 0 else 0.0
        theta_t = (theta_t_call + theta_t_put) / 2

        if theta_t < 1e-6:
            continue   # can't compute DER without theoretical theta

        der = theta_r / theta_t if theta_r > 0 else 1.0
        der = float(np.clip(der, 0.01, 10.0))   # cap for numerical safety

        der_surface[strike] = der
        urgency_map[strike] = urgency
        pos_weights[strike] = leg.position_weight(chain.spot, sigma)

    if not der_surface:
        # No data — return neutral DER (no abnormal decay)
        current_urgency = _urgency_from_chain(chain, now_ms)
        return DIEOutput(
            der_surface={},
            der_chain=1.0,
            abnormal_decay_strikes=[],
            urgency=current_urgency,
        )

    # Urgency-weighted aggregate DER
    total_weight = sum(pos_weights[s] * urgency_map[s] for s in der_surface)
    if total_weight > 1e-12:
        der_chain = sum(
            der_surface[s] * pos_weights[s] * urgency_map[s]
            for s in der_surface
        ) / total_weight
    else:
        der_chain = float(np.mean(list(der_surface.values())))

    # Abnormal strikes
    abnormal = [s for s, der in der_surface.items() if abs(der - 1.0) > _ABNORMAL_THRESHOLD]
    abnormal.sort(key=lambda s: abs(der_surface[s] - 1.0), reverse=True)

    # Representative urgency (max across surface)
    urgency_val = max(urgency_map.values()) if urgency_map else 0.0

    return DIEOutput(
        der_surface=der_surface,
        der_chain=float(np.clip(der_chain, 0.01, 10.0)),
        abnormal_decay_strikes=abnormal,
        urgency=urgency_val,
    )


def _realized_theta(current_ltp: float, prev_ltp: float) -> float:
    """Actual price decay: how much value was lost since last tick."""
    if prev_ltp <= 0 or current_ltp < 0:
        return 0.0
    decay = prev_ltp - current_ltp
    return max(decay, 0.0)   # only positive decay counts


def _urgency_from_chain(chain: ChainSnapshot, now_ms: int) -> float:
    """Best-effort urgency when DER surface is empty."""
    for leg in chain.legs.values():
        if leg.expiry and leg.expiry > now_ms:
            tau = (leg.expiry - now_ms) / 1000 / _SECONDS_PER_YEAR
            return math.exp(-max(tau, 1e-6) * 10.0)
    return 0.5   # mid-session default
