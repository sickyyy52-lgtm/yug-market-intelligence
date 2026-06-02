"""Data models for Igrix engine layer — ChainSnapshot, OptionLeg, engine outputs."""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from enum import IntEnum
from typing import Optional


class VRERegime(IntEnum):
    COMPRESSION = 0
    NORMAL = 1
    EXPANSION = 2
    PANIC = 3

    @property
    def label(self) -> str:
        return self.name


# ── Option chain aggregation ────────────────────────────────────────────────

@dataclass
class OptionLeg:
    """Aggregated call + put data for a single strike."""
    strike: float

    # Call side
    gamma_call: float = 0.0
    oi_call: float = 0.0
    iv_call: float = 0.0
    delta_call: float = 0.0
    theta_call: float = 0.0
    ltp_call: float = 0.0
    bid_call: float = 0.0
    ask_call: float = 0.0
    volume_call: float = 0.0
    ofi_call: float = 0.0
    expiry_call: Optional[int] = None   # ms timestamp

    # Put side
    gamma_put: float = 0.0
    oi_put: float = 0.0
    iv_put: float = 0.0
    delta_put: float = 0.0
    theta_put: float = 0.0
    ltp_put: float = 0.0
    bid_put: float = 0.0
    ask_put: float = 0.0
    volume_put: float = 0.0
    ofi_put: float = 0.0
    expiry_put: Optional[int] = None

    # OI from previous tick for velocity computation
    prev_oi_call: float = 0.0
    prev_oi_put: float = 0.0
    prev_volume_call: float = 0.0
    prev_volume_put: float = 0.0
    prev_ltp_call: float = 0.0
    prev_ltp_put: float = 0.0

    @property
    def total_oi(self) -> float:
        return self.oi_call + self.oi_put

    @property
    def total_volume(self) -> float:
        return self.volume_call + self.volume_put

    @property
    def total_ofi(self) -> float:
        return self.ofi_call + self.ofi_put

    @property
    def expiry(self) -> Optional[int]:
        return self.expiry_call or self.expiry_put

    def position_weight(self, spot: float, sigma: float) -> float:
        """P̂(K̂) = OI × exp(-distance²/2σ²)."""
        proximity = math.exp(-((self.strike - spot) ** 2) / (2 * sigma ** 2))
        return self.total_oi * proximity


@dataclass
class ChainSnapshot:
    """Aggregated option chain for one market at one timestamp — engine input."""
    market_id: str
    timestamp_ms: int
    spot: float
    futures_near: float
    legs: dict[float, OptionLeg]        # strike → OptionLeg
    session_volume_60s: float = 0.0     # rolling 60s total volume (for MSE normalisation)
    prior_lci: float = 0.5              # ECF LCI from previous cycle (fed to VRE)
    iv_history: list[float] = field(default_factory=list)   # ATM IV history for IV rank

    def atm_band_strikes(self, atm_band_pct: float) -> list[float]:
        band = self.spot * atm_band_pct
        return [s for s in self.legs if abs(s - self.spot) <= band]

    def sigma_for_proximity(self, atm_band_pct: float) -> float:
        """σ for Gaussian proximity weight — set to ATM band width."""
        return self.spot * atm_band_pct

    def position_weights(self, atm_band_pct: float) -> dict[float, float]:
        """P̂(K̂) for all active strikes."""
        sigma = self.sigma_for_proximity(atm_band_pct)
        return {
            strike: leg.position_weight(self.spot, sigma)
            for strike, leg in self.legs.items()
        }

    def active_legs(self) -> list[OptionLeg]:
        return [leg for leg in self.legs.values() if leg.total_oi > 0 or leg.total_volume > 0]


# ── Engine output contracts ──────────────────────────────────────────────────

@dataclass
class GEXOutput:
    gsi: float                          # [-1, +1] gamma strike index
    k_flip: float                       # GEX flip strike (price units)
    gex_surface: dict[float, float]     # strike → nGEX
    gex_wall_strength: float            # max |nGEX| in ATM band
    gex_instability: float              # coefficient of variation


@dataclass
class VREOutput:
    regime_vector: list[float]          # [P(COMPRESSION), P(NORMAL), P(EXPANSION), P(PANIC)]
    current_regime: VRERegime
    regime_confidence: float
    iv_rank: float                      # percentile [0, 1]


@dataclass
class SPEOutput:
    spi_surface: dict[float, float]     # strike → SPI
    spi_agg: float                      # [-1, +1] tanh-compressed aggregate
    dominant_strikes: list[float]       # top 3 by SPI magnitude
    weights_used: dict[str, float]      # actual w1..w5 after any OI lag adjustment


@dataclass
class DIEOutput:
    der_surface: dict[float, float]     # strike → DER
    der_chain: float                    # urgency-weighted aggregate DER
    abnormal_decay_strikes: list[float] # |DER - 1.0| > 0.3
    urgency: float                      # exp(-τ × 10)


@dataclass
class LTFOutput:
    p_trap_surface: dict[float, float]  # strike → P_trap [0, 1]
    ti: float                           # aggregate trap index (normalised)
    trap_strikes: list[float]           # P_trap > 0.60, sorted by probability
    liquidity_warning: bool             # TI_norm > 0.40


@dataclass
class ECFOutput:
    lci: float          # [0, 1] liquidity concentration index → fed to VRE
    entropy: float      # Shannon entropy H
    cog: float          # capital center of gravity (price units)
    cog_norm: float     # (CoG - spot) / spot


@dataclass
class MSEOutput:
    mse_score: float    # [-1, +1] institutional OFI signal


@dataclass
class EngineOutputs:
    """All 7 engine outputs from one computation cycle."""
    market_id: str
    timestamp_ms: int
    gex: GEXOutput
    vre: VREOutput
    spe: SPEOutput
    die: DIEOutput
    ltf: LTFOutput
    ecf: ECFOutput
    mse: MSEOutput
