"""MSE Engine — Market Signature Engine (Layer L4, parallel tier).

Formula (Igrix v3.1 §10):
  OFI_n(K̂) = OFI(K̂) / session_volume_rolling_60s
  OFI_agg   = Σ[OFI_n(K̂) × P̂(K̂)] / Σ[P̂(K̂)]
  MSE_score = tanh(OFI_agg × mse_sensitivity)  ∈ [-1, +1]

Positive score = net institutional buying.
Negative score = net institutional selling / distribution.
"""
from __future__ import annotations

import math

import numpy as np

from shared.schemas.mbp import MarketBehavioralProfile
from .models import ChainSnapshot, MSEOutput


def compute_mse(chain: ChainSnapshot, mbp: MarketBehavioralProfile) -> MSEOutput:
    session_vol = max(chain.session_volume_60s, 1.0)
    sigma = chain.sigma_for_proximity(mbp.atm_band_pct)

    ofi_n: dict[float, float] = {}
    pos_weights: dict[float, float] = {}

    for strike, leg in chain.legs.items():
        # Normalised OFI per strike
        ofi_normalised = leg.total_ofi / session_vol
        ofi_n[strike] = ofi_normalised
        pos_weights[strike] = leg.position_weight(chain.spot, sigma)

    if not ofi_n:
        return MSEOutput(mse_score=0.0)

    total_weight = sum(pos_weights.values())
    if total_weight > 1e-12:
        ofi_agg = sum(ofi_n[s] * pos_weights[s] for s in ofi_n) / total_weight
    else:
        ofi_agg = float(np.mean(list(ofi_n.values())))

    mse_score = float(math.tanh(ofi_agg * mbp.mse_sensitivity))
    mse_score = float(np.clip(mse_score, -1.0, 1.0))

    return MSEOutput(mse_score=mse_score)
