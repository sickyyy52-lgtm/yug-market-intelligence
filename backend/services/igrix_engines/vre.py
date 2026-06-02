"""VRE Engine — Volatility Regime Engine (Layer L4, runs SECOND, depends on GEX→GSI).

4-state HMM: COMPRESSION | NORMAL | EXPANSION | PANIC
Observation vector O(t) = [IV_rank_30d, skew_slope, GSI, LCI, IV_velocity]

HMM transition matrix A and emission parameters are PARAMETER-VERSIONED.
Initial values from Igrix v3.1 §10.
"""
from __future__ import annotations

import numpy as np

from shared.schemas.mbp import MarketBehavioralProfile
from .models import ChainSnapshot, VRERegime, VREOutput


# ── HMM transition matrix A (PARAMETER-VERSIONED) ────────────────────────────
# A[i, j] = P(state_j at t+1 | state_i at t)
_A = np.array([
    [0.85, 0.10, 0.04, 0.01],   # from COMPRESSION
    [0.08, 0.80, 0.10, 0.02],   # from NORMAL
    [0.05, 0.15, 0.70, 0.10],   # from EXPANSION
    [0.02, 0.08, 0.20, 0.70],   # from PANIC
], dtype=float)

# ── Emission model parameters — Gaussian per feature per state ───────────────
# Features: [iv_rank, skew_slope_norm, gsi, lci, iv_velocity]
# Shape: [n_states=4, n_features=5]
_EMIT_MEAN = np.array([
    [0.18, -0.05,  0.30, 0.62, 0.04],   # COMPRESSION: low IV, mild put skew, pinning GSI
    [0.45,  0.02,  0.25, 0.50, 0.10],   # NORMAL: moderate IV, balanced skew
    [0.72,  0.14, -0.15, 0.42, 0.26],   # EXPANSION: high IV, steeper skew, explosive GSI
    [0.91,  0.30, -0.38, 0.68, 0.52],   # PANIC: extreme IV, extreme skew
], dtype=float)

_EMIT_STD = np.array([
    [0.08, 0.06, 0.18, 0.12, 0.04],
    [0.12, 0.08, 0.18, 0.14, 0.08],
    [0.10, 0.09, 0.20, 0.15, 0.10],
    [0.06, 0.10, 0.18, 0.14, 0.12],
], dtype=float)

# ── State prior (used on first tick before any history) ──────────────────────
_UNIFORM_PRIOR = np.array([0.15, 0.60, 0.20, 0.05], dtype=float)


def compute_vre(
    chain: ChainSnapshot,
    gsi: float,
    mbp: MarketBehavioralProfile,
    prior_state_dist: list[float] | None = None,
) -> VREOutput:
    """
    Args:
        chain: current chain snapshot (for IV data)
        gsi: GSI from GEX engine (required input per blueprint)
        mbp: market behavioral profile
        prior_state_dist: posterior from previous tick; uniform if None
    """
    iv_rank = _compute_iv_rank(chain)
    skew_slope = _compute_skew_slope(chain)
    iv_velocity = _compute_iv_velocity(chain)

    obs = np.array([iv_rank, skew_slope, gsi, chain.prior_lci, iv_velocity], dtype=float)

    prior = np.array(prior_state_dist, dtype=float) if prior_state_dist else _UNIFORM_PRIOR.copy()
    prior = prior / prior.sum()   # normalise for safety

    posterior = _hmm_step(obs, prior)

    current_regime = VRERegime(int(np.argmax(posterior)))
    regime_confidence = float(np.max(posterior))

    return VREOutput(
        regime_vector=posterior.tolist(),
        current_regime=current_regime,
        regime_confidence=regime_confidence,
        iv_rank=iv_rank,
    )


def _hmm_step(obs: np.ndarray, prior: np.ndarray) -> np.ndarray:
    """One step of HMM forward algorithm with diagonal-Gaussian emissions."""
    # Predict: propagate prior through transition matrix
    predicted = _A.T @ prior   # shape [4]

    # Emission log-likelihoods for numerical stability
    diff = obs[np.newaxis, :] - _EMIT_MEAN          # [4, 5]
    log_probs = -0.5 * np.sum((diff / _EMIT_STD) ** 2, axis=1)  # [4]
    log_probs -= log_probs.max()    # subtract max for stability
    emission_probs = np.exp(log_probs)

    # Update
    posterior = predicted * emission_probs
    total = posterior.sum()
    if total < 1e-300:
        return prior   # degenerate — keep prior
    return posterior / total


def _compute_iv_rank(chain: ChainSnapshot) -> float:
    """ATM IV percentile rank in the rolling history window."""
    if not chain.iv_history:
        # No history — estimate from current ATM IV
        atm_iv = _get_atm_iv(chain)
        # Heuristic: typical NIFTY IV range 0.08–0.35; rank proportionally
        return float(np.clip((atm_iv - 0.08) / (0.35 - 0.08), 0.0, 1.0))

    current_iv = _get_atm_iv(chain)
    history = chain.iv_history
    rank = float(np.sum(np.array(history) <= current_iv)) / len(history)
    return float(np.clip(rank, 0.0, 1.0))


def _get_atm_iv(chain: ChainSnapshot) -> float:
    """Return the IV of the closest-to-spot strike (average of call+put)."""
    if not chain.legs:
        return 0.18   # fallback to normal IV

    atm = min(chain.legs.keys(), key=lambda k: abs(k - chain.spot))
    leg = chain.legs[atm]
    ivs = [v for v in [leg.iv_call, leg.iv_put] if v > 0]
    return float(np.mean(ivs)) if ivs else 0.18


def _compute_skew_slope(chain: ChainSnapshot) -> float:
    """25-delta put IV minus 25-delta call IV, normalised.

    Finds strikes closest to ±25 delta (approx ±2σ from ATM) and
    computes put_iv - call_iv, then divides by ATM IV for normalisation.
    Returns 0 if insufficient data.
    """
    if len(chain.legs) < 3:
        return 0.0

    # Sort strikes
    strikes = sorted(chain.legs.keys())
    spot = chain.spot
    atm_iv = _get_atm_iv(chain)
    if atm_iv < 1e-6:
        return 0.0

    # 25-delta strikes are approximately ATM ± 0.5σ_annual in log-space
    # For a rough estimate, use strikes ≈ ±3–4% from spot
    otm_put_target = spot * 0.97
    otm_call_target = spot * 1.03

    put_strike = min(strikes, key=lambda k: abs(k - otm_put_target))
    call_strike = min(strikes, key=lambda k: abs(k - otm_call_target))

    put_leg = chain.legs[put_strike]
    call_leg = chain.legs[call_strike]

    iv_put_otm = put_leg.iv_put if put_leg.iv_put > 0 else 0.0
    iv_call_otm = call_leg.iv_call if call_leg.iv_call > 0 else 0.0

    if iv_put_otm == 0 or iv_call_otm == 0:
        return 0.0

    return float(np.clip((iv_put_otm - iv_call_otm) / atm_iv, -1.0, 1.0))


def _compute_iv_velocity(chain: ChainSnapshot) -> float:
    """Rate of change of ATM IV over the history window, normalised."""
    if len(chain.iv_history) < 2:
        return 0.0
    recent = chain.iv_history[-5:]   # last 5 readings
    if len(recent) < 2:
        return 0.0
    # Linear trend slope normalised by mean IV
    x = np.arange(len(recent), dtype=float)
    y = np.array(recent, dtype=float)
    slope = float(np.polyfit(x, y, 1)[0])
    mean_iv = float(np.mean(y))
    velocity = slope / mean_iv if mean_iv > 1e-6 else 0.0
    return float(np.clip(velocity * 10, 0.0, 1.0))   # scale to [0, 1]
