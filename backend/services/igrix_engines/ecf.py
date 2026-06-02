"""ECF Engine — Entropy & Capital Flow Engine (Layer L4, parallel tier).

Formula (Igrix v3.1 §10):
  q(K̂) = [P̂ + L̂ + |OFI_n| + LW_norm] / Z   (normalised probability distribution)
  H = -Σ q(K̂) × log₂(q(K̂))                  (Shannon entropy)
  LCI = 1 - H / H_max,  H_max = log₂(N)       → fed to VRE next cycle
  CoG = Σ[K̂ × LW(K̂)] / Σ[LW(K̂)]            (capital center of gravity)
"""
from __future__ import annotations

import math

import numpy as np

from shared.schemas.mbp import MarketBehavioralProfile
from .models import ChainSnapshot, ECFOutput


def compute_ecf(chain: ChainSnapshot, mbp: MarketBehavioralProfile) -> ECFOutput:
    legs = [leg for leg in chain.legs.values() if leg.total_oi > 0]
    if len(legs) < 2:
        return ECFOutput(lci=0.5, entropy=1.0, cog=chain.spot, cog_norm=0.0)

    sigma = chain.sigma_for_proximity(mbp.atm_band_pct)
    n_active = len(legs)

    # ── Build distribution q(K̂) ─────────────────────────────────────────────
    components: list[tuple[float, float, float, float, float]] = []  # (strike, P̂, L̂, |OFI_n|, LW_norm)

    pos_weights = []
    liq_scores = []
    ofi_norms = []
    cap_weights = []

    for leg in legs:
        # P̂ = position weight
        p_hat = leg.position_weight(chain.spot, sigma)
        pos_weights.append(p_hat)

        # L̂ = liquidity (inverted bid-ask spread, normalised)
        avg_ltp = (leg.ltp_call + leg.ltp_put) / 2 if (leg.ltp_call + leg.ltp_put) > 0 else 1.0
        avg_spread = (
            _spread(leg.bid_call, leg.ask_call) + _spread(leg.bid_put, leg.ask_put)
        ) / 2
        l_hat = max(1.0 - avg_spread / max(avg_ltp, 1e-6), 0.0)
        liq_scores.append(l_hat)

        # |OFI_n| = normalised OFI magnitude
        total_vol = max(chain.session_volume_60s, 1.0)
        ofi_n = abs(leg.total_ofi) / total_vol
        ofi_norms.append(ofi_n)

        # LW = capital weight (OI × price)
        lw = leg.total_oi * ((leg.ltp_call + leg.ltp_put) / 2 if (leg.ltp_call + leg.ltp_put) > 0 else 0.0)
        cap_weights.append(max(lw, 0.0))

    # Normalise each component to [0, 1]
    def _safe_norm(arr: list[float]) -> list[float]:
        mx = max(arr) if max(arr) > 1e-12 else 1.0
        return [v / mx for v in arr]

    p_norm = _safe_norm(pos_weights)
    l_norm = liq_scores   # already [0, 1]
    ofi_norm = _safe_norm(ofi_norms)
    lw_norm = _safe_norm(cap_weights)

    # q(K̂) = sum of 4 components, normalised to sum = 1
    raw_q = [p_norm[i] + l_norm[i] + ofi_norm[i] + lw_norm[i] for i in range(n_active)]
    total_q = sum(raw_q)
    if total_q < 1e-12:
        q = [1.0 / n_active] * n_active
    else:
        q = [v / total_q for v in raw_q]

    # ── Shannon entropy ──────────────────────────────────────────────────────
    entropy = -sum(qi * math.log2(qi) for qi in q if qi > 1e-300)

    # ── LCI ─────────────────────────────────────────────────────────────────
    h_max = math.log2(n_active) if n_active > 1 else 1.0
    lci = float(np.clip(1.0 - entropy / h_max, 0.0, 1.0))

    # ── Capital Center of Gravity ────────────────────────────────────────────
    strikes = [leg.strike for leg in legs]
    lw_total = sum(cap_weights)
    if lw_total > 1e-12:
        cog = sum(strikes[i] * cap_weights[i] for i in range(n_active)) / lw_total
    else:
        cog = chain.spot

    cog_norm = (cog - chain.spot) / chain.spot if chain.spot > 0 else 0.0

    return ECFOutput(
        lci=lci,
        entropy=entropy,
        cog=cog,
        cog_norm=float(np.clip(cog_norm, -0.10, 0.10)),
    )


def _spread(bid: float, ask: float) -> float:
    if bid <= 0 or ask <= 0 or ask < bid:
        return 1.0
    return ask - bid
