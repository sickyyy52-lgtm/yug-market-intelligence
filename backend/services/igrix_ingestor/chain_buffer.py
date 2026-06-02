"""ChainBuffer — aggregates NormalizedTick stream into ChainSnapshots.

Receives NormalizedTick objects from the Dhan WebSocket adapter and
accumulates them by (market_id, strike, instrument_type). On each flush
(triggered by the pipeline every N seconds) it produces a ChainSnapshot
ready for engine computation.

Rolling 60-second volume is maintained for MSE normalisation.
Previous-tick OI and volume are preserved per leg for velocity computation.
"""
from __future__ import annotations

import collections
import logging
import time
from collections import defaultdict, deque
from typing import Any

from shared.schemas.udcs import InstrumentType, NormalizedTick
from services.igrix_engines.models import ChainSnapshot, OptionLeg

log = logging.getLogger(__name__)

# ── Volume window for rolling 60s session volume (MSE) ───────────────────────
_VOLUME_WINDOW_S = 60.0


class ChainBuffer:
    """Per-market tick accumulator → ChainSnapshot producer."""

    def __init__(self, market_id: str) -> None:
        self.market_id = market_id

        # Current tick state per strike
        self._legs: dict[float, OptionLeg] = {}

        # Spot and futures from index ticks
        self._spot: float = 0.0
        self._futures_near: float = 0.0

        # Rolling 60s volume tracker: deque of (timestamp_s, volume)
        self._volume_ring: deque[tuple[float, float]] = deque()
        self._total_volume_60s: float = 0.0

    def ingest(self, tick: NormalizedTick) -> None:
        """Accept one NormalizedTick and update the accumulated chain state."""
        # Spot / index update
        if tick.instrument_type == InstrumentType.INDEX:
            self._spot = tick.ltp
            if tick.futures_near:
                self._futures_near = tick.futures_near
            return

        # Futures front-month
        if tick.instrument_type == InstrumentType.FUTURE:
            self._futures_near = tick.ltp
            # Also update spot from futures if no index tick yet
            if self._spot == 0.0:
                self._spot = tick.spot
            return

        # Options
        if tick.instrument_type not in (InstrumentType.CALL, InstrumentType.PUT):
            return

        strike = tick.strike
        if strike <= 0:
            return

        # Get or create OptionLeg for this strike
        if strike not in self._legs:
            self._legs[strike] = OptionLeg(strike=strike)

        leg = self._legs[strike]

        # Track previous values for velocity computation
        if tick.instrument_type == InstrumentType.CALL:
            leg.prev_oi_call = leg.oi_call
            leg.prev_volume_call = leg.volume_call
            leg.prev_ltp_call = leg.ltp_call

            leg.gamma_call = tick.gamma
            leg.oi_call = tick.oi
            leg.iv_call = tick.iv
            leg.delta_call = tick.delta
            leg.theta_call = tick.theta
            leg.ltp_call = tick.ltp
            leg.bid_call = tick.bid
            leg.ask_call = tick.ask
            leg.volume_call = tick.volume
            leg.ofi_call = tick.ofi
            leg.expiry_call = tick.expiry

        else:  # PUT
            leg.prev_oi_put = leg.oi_put
            leg.prev_volume_put = leg.volume_put
            leg.prev_ltp_put = leg.ltp_put

            leg.gamma_put = tick.gamma
            leg.oi_put = tick.oi
            leg.iv_put = tick.iv
            leg.delta_put = tick.delta
            leg.theta_put = tick.theta
            leg.ltp_put = tick.ltp
            leg.bid_put = tick.bid
            leg.ask_put = tick.ask
            leg.volume_put = tick.volume
            leg.ofi_put = tick.ofi
            leg.expiry_put = tick.expiry

        # Update spot from option tick if still missing
        if self._spot == 0.0 and tick.spot > 0:
            self._spot = tick.spot

        # Rolling 60s volume
        self._add_volume(tick.volume)

    def snapshot(self) -> ChainSnapshot | None:
        """Produce a ChainSnapshot from current accumulated state.

        Returns None if there is insufficient data (no spot price).
        """
        if self._spot <= 0:
            log.debug("ChainBuffer[%s]: no spot price yet, skipping snapshot", self.market_id)
            return None

        if not self._legs:
            log.debug("ChainBuffer[%s]: no option legs accumulated yet", self.market_id)
            return None

        self._evict_stale_volume()

        return ChainSnapshot(
            market_id=self.market_id,
            timestamp_ms=int(time.time() * 1000),
            spot=self._spot,
            futures_near=self._futures_near or self._spot,
            legs=dict(self._legs),   # shallow copy — legs are mutated in-place next tick
            session_volume_60s=self._total_volume_60s,
        )

    def has_data(self) -> bool:
        return self._spot > 0 and bool(self._legs)

    # ── Internal helpers ─────────────────────────────────────────────────────

    def _add_volume(self, volume: float) -> None:
        now = time.time()
        self._volume_ring.append((now, volume))
        self._total_volume_60s += volume
        self._evict_stale_volume()

    def _evict_stale_volume(self) -> None:
        cutoff = time.time() - _VOLUME_WINDOW_S
        while self._volume_ring and self._volume_ring[0][0] < cutoff:
            _, vol = self._volume_ring.popleft()
            self._total_volume_60s = max(self._total_volume_60s - vol, 0.0)


# ── Global buffer registry ────────────────────────────────────────────────────
_buffers: dict[str, ChainBuffer] = {}


def get_buffer(market_id: str) -> ChainBuffer:
    if market_id not in _buffers:
        _buffers[market_id] = ChainBuffer(market_id)
    return _buffers[market_id]
