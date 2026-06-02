"""GEX Engine — Gamma Exposure (Layer L4, runs FIRST every cycle).

Formulas (Igrix v3.1 §10):
  nGEX(K̂) = [(γ_calls × OI_calls) - (γ_puts × OI_puts)] × spot × (lot_size × tick_size)
  K̂_flip   = first strike where cumulative nGEX crosses zero (positive → negative)
  GSI      = tanh(net_gex / max|nGEX|)  ∈ [-1, +1]
  instability = std(nGEX) / mean(|nGEX|)  (coefficient of variation)
"""
from __future__ import annotations

import math

import numpy as np

from shared.schemas.mbp import MarketBehavioralProfile
from .models import ChainSnapshot, GEXOutput


def compute_gex(chain: ChainSnapshot, mbp: MarketBehavioralProfile) -> GEXOutput:
    contract_multiplier = mbp.lot_size * mbp.tick_size
    atm_band = chain.spot * mbp.atm_band_pct

    ngex: dict[float, float] = {}
    for strike, leg in chain.legs.items():
        raw_gex = (leg.gamma_call * leg.oi_call) - (leg.gamma_put * leg.oi_put)
        ngex[strike] = raw_gex * chain.spot * contract_multiplier

    if not ngex:
        return GEXOutput(
            gsi=0.0, k_flip=chain.spot, gex_surface={},
            gex_wall_strength=0.0, gex_instability=0.0,
        )

    # ── GEX flip point ───────────────────────────────────────────────────────
    k_flip = _find_flip_point(ngex, chain.spot)

    # ── Gamma Strike Index ───────────────────────────────────────────────────
    net_gex = sum(ngex.values())
    max_abs = max(abs(v) for v in ngex.values())
    gsi = math.tanh(net_gex / max_abs) if max_abs > 1e-12 else 0.0
    gsi = float(np.clip(gsi, -1.0, 1.0))

    # ── Wall strength (ATM band only) ────────────────────────────────────────
    atm_vals = [v for s, v in ngex.items() if abs(s - chain.spot) <= atm_band]
    wall_vals = atm_vals if atm_vals else list(ngex.values())
    gex_wall_strength = max(abs(v) for v in wall_vals)

    # ── Surface instability (coefficient of variation) ───────────────────────
    arr = np.array(list(ngex.values()), dtype=float)
    mean_abs = float(np.mean(np.abs(arr)))
    gex_instability = float(np.std(arr) / mean_abs) if mean_abs > 1e-12 else 0.0
    gex_instability = min(gex_instability, 5.0)   # numerical cap

    return GEXOutput(
        gsi=gsi,
        k_flip=k_flip,
        gex_surface=ngex,
        gex_wall_strength=gex_wall_strength,
        gex_instability=gex_instability,
    )


def _find_flip_point(ngex: dict[float, float], spot: float) -> float:
    """First strike (ascending) where cumulative nGEX crosses positive → negative."""
    sorted_strikes = sorted(ngex)
    cumsum = 0.0
    prev = 0.0
    for s in sorted_strikes:
        prev = cumsum
        cumsum += ngex[s]
        if prev > 0 and cumsum <= 0:
            return s
    # No flip found — return the strike with the most negative nGEX near spot
    candidates = sorted(ngex, key=lambda k: (ngex[k], abs(k - spot)))
    return candidates[0] if candidates else spot
