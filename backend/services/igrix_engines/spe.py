"""SPE Engine — Strike Pressure Engine (Layer L4, parallel tier).

Formula (Igrix v3.1 §10):
  SPI(K̂) = w1×OI_vel + w2×γn + w3×dist_weight + w4×L̂ + w5×vol_vel
  SPI_agg = tanh(weighted mean of SPI across chain)

OI lag adjustment: if data_flags['oi_lag'] == True, w1 *= 0.40 then renormalise.
"""
from __future__ import annotations

import math

import numpy as np

from shared.schemas.mbp import MarketBehavioralProfile
from .models import ChainSnapshot, SPEOutput


def compute_spe(
    chain: ChainSnapshot,
    mbp: MarketBehavioralProfile,
    oi_lag: bool = False,
) -> SPEOutput:
    weights = _get_weights(mbp, oi_lag)
    w1, w2, w3, w4, w5 = weights["w1"], weights["w2"], weights["w3"], weights["w4"], weights["w5"]

    sigma = chain.sigma_for_proximity(mbp.atm_band_pct)
    atm_gamma = _atm_gamma(chain)
    session_vol_avg = chain.session_volume_60s / max(len(chain.legs), 1)

    spi_surface: dict[float, float] = {}
    pos_weights: dict[float, float] = {}

    for strike, leg in chain.legs.items():
        # w1: OI velocity (dOI/dt normalised by session average)
        oi_delta = (leg.oi_call - leg.prev_oi_call) + (leg.oi_put - leg.prev_oi_put)
        avg_session_oi = max((leg.oi_call + leg.oi_put) * 0.01, 1.0)
        oi_vel = float(np.clip(oi_delta / avg_session_oi, -1.0, 1.0))

        # w2: gamma normalised by ATM gamma
        leg_gamma = (leg.gamma_call + leg.gamma_put) / 2
        gamma_n = float(np.clip(leg_gamma / atm_gamma, -1.0, 1.0)) if atm_gamma > 1e-12 else 0.0

        # w3: Gaussian distance weight (always positive)
        dist_weight = math.exp(-((strike - chain.spot) ** 2) / (2 * sigma ** 2))

        # w4: bid-ask spread inverted (tight spread = high; normalised 0–1)
        avg_spread = (
            _spread(leg.bid_call, leg.ask_call) +
            _spread(leg.bid_put, leg.ask_put)
        ) / 2
        mid = (leg.ltp_call + leg.ltp_put) / 2 if (leg.ltp_call + leg.ltp_put) > 0 else 1.0
        spread_pct = avg_spread / mid if mid > 1e-6 else 1.0
        liquidity = float(np.clip(1.0 - min(spread_pct, 1.0), 0.0, 1.0))

        # w5: volume velocity (dVol/dt normalised)
        vol_delta = (leg.volume_call - leg.prev_volume_call) + (leg.volume_put - leg.prev_volume_put)
        vol_vel = float(np.clip(vol_delta / max(session_vol_avg, 1.0), -1.0, 1.0))

        # Directional SPI (positive = upside pressure, negative = downside)
        # Use call-side signals as positive, put-side as negative
        call_pressure = w1 * oi_vel + w2 * gamma_n + w3 * dist_weight + w4 * liquidity + w5 * vol_vel
        # SPE gives directional signal — above spot = call pressure is bullish
        direction = 1.0 if strike >= chain.spot else -1.0
        spi = direction * call_pressure

        spi_surface[strike] = float(np.clip(spi, -2.0, 2.0))
        pos_weights[strike] = leg.position_weight(chain.spot, sigma)

    if not spi_surface:
        return SPEOutput(spi_surface={}, spi_agg=0.0, dominant_strikes=[], weights_used=weights)

    # Weighted aggregate → tanh compress to [-1, +1]
    total_weight = sum(pos_weights.values())
    if total_weight > 1e-12:
        raw_agg = sum(spi_surface[s] * pos_weights[s] for s in spi_surface) / total_weight
    else:
        raw_agg = float(np.mean(list(spi_surface.values())))

    spi_agg = float(math.tanh(raw_agg))

    # Top 3 dominant strikes by absolute SPI magnitude
    dominant = sorted(spi_surface, key=lambda k: abs(spi_surface[k]), reverse=True)[:3]

    return SPEOutput(
        spi_surface=spi_surface,
        spi_agg=spi_agg,
        dominant_strikes=dominant,
        weights_used=weights,
    )


def _get_weights(mbp: MarketBehavioralProfile, oi_lag: bool) -> dict[str, float]:
    w = dict(mbp.spe_weights)   # copy
    if oi_lag:
        w["w1"] = w["w1"] * 0.40
        total = sum(w.values())
        w = {k: v / total for k, v in w.items()}   # renormalise to sum = 1.0
    return w


def _atm_gamma(chain: ChainSnapshot) -> float:
    if not chain.legs:
        return 1e-6
    atm = min(chain.legs.keys(), key=lambda k: abs(k - chain.spot))
    leg = chain.legs[atm]
    return max(leg.gamma_call, leg.gamma_put, 1e-6)


def _spread(bid: float, ask: float) -> float:
    if bid <= 0 or ask <= 0 or ask < bid:
        return 1.0   # treat as wide spread when data missing
    return ask - bid
