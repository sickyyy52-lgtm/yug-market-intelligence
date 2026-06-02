"""LTF Engine — Liquidity Trap Finder (Layer L4, parallel tier).

Formula (Igrix v3.1 §10):
  Absorption(K̂) = 1 - |OFI_net| / (OI × avg_trade_size)
  P_trap(K̂)    = sigmoid(-Absorption × 5 + 2.5)  ∈ [0, 1]
  TI_norm       = Σ_{K̂: P_trap > 0.60} P̂(K̂) / Σ_all P̂(K̂)
  liquidity_warning = TI_norm > 0.40
"""
from __future__ import annotations

import math

import numpy as np

from shared.schemas.mbp import MarketBehavioralProfile
from .models import ChainSnapshot, LTFOutput

_SIGMOID_MULTIPLY = 5.0
_SIGMOID_OFFSET = 2.5
_TRAP_THRESHOLD = 0.60
_WARNING_THRESHOLD = 0.40


def compute_ltf(chain: ChainSnapshot, mbp: MarketBehavioralProfile) -> LTFOutput:
    sigma = chain.sigma_for_proximity(mbp.atm_band_pct)

    p_trap_surface: dict[float, float] = {}
    pos_weights: dict[float, float] = {}

    for strike, leg in chain.legs.items():
        # Directional OFI: positive = bullish pressure (calls bought / puts sold)
        directional_ofi = leg.ofi_call - leg.ofi_put
        total_vol = max(leg.total_volume, 1.0)
        # Absorption: how much of flow is absorbed (1 = fully absorbed, 0 = all directional)
        ofi_pressure = abs(directional_ofi) / total_vol
        absorption = float(np.clip(1.0 - ofi_pressure, 0.0, 1.0))

        p_trap = _sigmoid(absorption)
        p_trap_surface[strike] = p_trap
        pos_weights[strike] = leg.position_weight(chain.spot, sigma)

    if not p_trap_surface:
        return LTFOutput(p_trap_surface={}, ti=0.0, trap_strikes=[], liquidity_warning=False)

    total_pos_weight = sum(pos_weights.values())

    # Trap index — weighted by position weight, filtered by threshold
    trap_weight = sum(
        pos_weights[s] for s, p in p_trap_surface.items() if p > _TRAP_THRESHOLD
    )
    ti_norm = (trap_weight / total_pos_weight) if total_pos_weight > 1e-12 else 0.0

    trap_strikes = sorted(
        [s for s, p in p_trap_surface.items() if p > _TRAP_THRESHOLD],
        key=lambda s: p_trap_surface[s],
        reverse=True,
    )

    return LTFOutput(
        p_trap_surface=p_trap_surface,
        ti=float(np.clip(ti_norm, 0.0, 1.0)),
        trap_strikes=trap_strikes,
        liquidity_warning=ti_norm > _WARNING_THRESHOLD,
    )


def _sigmoid(absorption: float) -> float:
    """P_trap = 1 / (1 + exp(absorption × 5 - 2.5)) — DECREASING in absorption.
    Low absorption (high directional OFI) → high P_trap (trap detected).
    High absorption (flow absorbed by market) → low P_trap (no trap).
    """
    exponent = absorption * _SIGMOID_MULTIPLY - _SIGMOID_OFFSET
    # 1 / (1 + exp(exponent)) — decreasing sigmoid
    if exponent >= 500:
        return 0.0
    if exponent <= -500:
        return 1.0
    return float(1.0 / (1.0 + math.exp(exponent)))
