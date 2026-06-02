"""
Universal Data Contract Schema (UDCS) — Igrix v3.0
The single contract for all data flowing between services.
Ticks that fail Pydantic v2 strict validation are REJECTED — never passed downstream.
"""
from __future__ import annotations

from datetime import date
from enum import Enum
from typing import Any

from pydantic import BaseModel, ConfigDict, field_validator, model_validator


class InstrumentType(str, Enum):
    CALL = "CALL"
    PUT = "PUT"
    FUTURE = "FUTURE"
    INDEX = "INDEX"


class FeedSource(str, Enum):
    DHAN = "DHAN"
    NSE_INTERNAL = "NSE_INTERNAL"
    SYNTHETIC = "SYNTHETIC"  # backtest / mock


class NormalizedTick(BaseModel):
    model_config = ConfigDict(strict=True)

    # ── Identity (all MBP-driven — UDCS invariant: no hardcoded market IDs)
    market_id: str          # key into MBP registry e.g. "NIFTY_INDEX"
    instrument_id: str      # e.g. "NIFTY25MAR22000CE"
    instrument_type: InstrumentType
    source_id: str          # DSR source_id — used for isolation gate

    # ── Contract geometry
    strike: float
    expiry: date
    spot: float
    futures_near: float

    # ── Options data
    ltp: float
    bid: float
    ask: float
    volume: int
    oi: int

    # ── Greeks
    delta: float    # ∈ [-1, 1]
    gamma: float    # >= 0
    theta: float    # <= 0 for long options
    vega: float
    iv: float       # annualised decimal, > 0, < 5.0

    # ── Microstructure
    ofi: float      # order flow imbalance (normalised)

    # ── Metadata
    timestamp_ms: int
    source: FeedSource
    source_confidence: float    # 0.0 – 1.0
    data_flags: dict[str, Any]  # stale_oi, oi_lag, feed_status, etc.

    @field_validator("strike")
    @classmethod
    def strike_positive(cls, v: float) -> float:
        if v <= 0:
            raise ValueError(f"strike must be > 0, got {v}")
        return v

    @field_validator("iv")
    @classmethod
    def iv_range(cls, v: float) -> float:
        if not (0 < v < 5.0):
            raise ValueError(f"iv must be in (0, 5.0), got {v} — suspect tick")
        return v

    @field_validator("delta")
    @classmethod
    def delta_range(cls, v: float) -> float:
        if abs(v) > 1.0:
            raise ValueError(f"|delta| must be <= 1.0, got {v}")
        return v

    @field_validator("gamma")
    @classmethod
    def gamma_non_negative(cls, v: float) -> float:
        if v < 0:
            raise ValueError(f"gamma must be >= 0, got {v}")
        return v

    @field_validator("source_confidence")
    @classmethod
    def confidence_range(cls, v: float) -> float:
        if not (0.0 <= v <= 1.0):
            raise ValueError(f"source_confidence must be in [0, 1], got {v}")
        return v

    @model_validator(mode="after")
    def ltp_within_spread(self) -> "NormalizedTick":
        spread_2pct = (self.ask - self.bid) * 0.02
        if self.bid > 0 and self.ask > 0:
            if not (self.bid - spread_2pct <= self.ltp <= self.ask + spread_2pct):
                self.data_flags["bad_spread"] = True
        return self


class RejectedTickEvent(BaseModel):
    timestamp_ms: int
    source_id: str
    raw_payload: dict[str, Any]
    rejection_reason: str
    market_id: str | None = None
