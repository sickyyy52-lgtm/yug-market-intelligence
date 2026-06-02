"""Igrix Engine Pipeline — orchestrates the full GEX → VRE → parallel(SPE,DIE,LTF,ECF,MSE) cycle.

Execution order (architecture-locked):
  1. GEX  (produces GSI → required by VRE)
  2. VRE  (produces regime → required by fusion)
  3. SPE, DIE, LTF, ECF, MSE  (parallel — independent of each other)
  4. Fusion → UMSV dict

The pipeline is stateful: it holds the VRE posterior and ECF LCI across ticks.
"""
from __future__ import annotations

import asyncio
import logging
from typing import Any

from shared.schemas.mbp import MarketBehavioralProfile, get_mbp
from .models import ChainSnapshot, EngineOutputs
from .gex import compute_gex
from .vre import compute_vre
from .spe import compute_spe
from .die import compute_die
from .ltf import compute_ltf
from .ecf import compute_ecf
from .mse import compute_mse
from .fusion import compute_umsv

logger = logging.getLogger(__name__)


class IgrixPipeline:
    """Per-market stateful engine pipeline."""

    def __init__(self, market_id: str) -> None:
        self.market_id = market_id
        self._mbp: MarketBehavioralProfile = get_mbp(market_id)

        # Persistent state across ticks
        self._vre_posterior: list[float] | None = None   # HMM state distribution
        self._prior_lci: float = 0.5                      # ECF → VRE feedback
        self._iv_history: list[float] = []               # for IV rank computation
        self._prior_spot: float | None = None             # for spot_change_pct
        self._conviction_streak: int = 1
        self._last_signal_state: str | None = None

    def run(
        self,
        chain: ChainSnapshot,
        data_flags: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Synchronous pipeline run — returns UMSV dict."""
        flags = data_flags or {}

        # Inject persistent state into chain
        chain.prior_lci = self._prior_lci
        chain.iv_history = self._iv_history.copy()

        # ── Step 1: GEX ──────────────────────────────────────────────────────
        gex_out = compute_gex(chain, self._mbp)

        # ── Step 2: VRE (depends on GSI from GEX) ────────────────────────────
        vre_out = compute_vre(
            chain,
            gsi=gex_out.gsi,
            mbp=self._mbp,
            prior_state_dist=self._vre_posterior,
        )

        # ── Step 3: Parallel engines ──────────────────────────────────────────
        oi_lag = bool(flags.get("oi_lag"))
        spe_out = compute_spe(chain, self._mbp, oi_lag=oi_lag)
        die_out = compute_die(chain, self._mbp)
        ltf_out = compute_ltf(chain, self._mbp)
        ecf_out = compute_ecf(chain, self._mbp)
        mse_out = compute_mse(chain, self._mbp)

        outputs = EngineOutputs(
            market_id=self.market_id,
            timestamp_ms=chain.timestamp_ms,
            gex=gex_out,
            vre=vre_out,
            spe=spe_out,
            die=die_out,
            ltf=ltf_out,
            ecf=ecf_out,
            mse=mse_out,
        )

        # ── Step 4: MHSA Fusion ───────────────────────────────────────────────
        spot_change_pct = self._compute_spot_change(chain.spot)
        umsv = compute_umsv(
            outputs=outputs,
            mbp=self._mbp,
            spot=chain.spot,
            spot_change_pct=spot_change_pct,
            conviction_streak_days=self._conviction_streak,
            data_flags=flags,
        )

        # ── Update persistent state ───────────────────────────────────────────
        self._vre_posterior = vre_out.regime_vector
        self._prior_lci = ecf_out.lci
        self._update_iv_history(vre_out.iv_rank * 0.35)  # iv_rank → approximate ATM IV
        self._update_conviction_streak(umsv["signal_state"])
        self._prior_spot = chain.spot

        return umsv

    def _compute_spot_change(self, current_spot: float) -> float:
        if self._prior_spot is None or self._prior_spot <= 0:
            return 0.0
        return round((current_spot - self._prior_spot) / self._prior_spot * 100, 2)

    def _update_iv_history(self, iv: float, max_len: int = 200) -> None:
        self._iv_history.append(iv)
        if len(self._iv_history) > max_len:
            self._iv_history = self._iv_history[-max_len:]

    def _update_conviction_streak(self, signal_state: str) -> None:
        if signal_state == self._last_signal_state:
            self._conviction_streak += 1
        else:
            self._conviction_streak = 1
        self._last_signal_state = signal_state


# ── Global registry of per-market pipelines ──────────────────────────────────
_pipelines: dict[str, IgrixPipeline] = {}


def get_pipeline(market_id: str) -> IgrixPipeline:
    if market_id not in _pipelines:
        _pipelines[market_id] = IgrixPipeline(market_id)
    return _pipelines[market_id]
