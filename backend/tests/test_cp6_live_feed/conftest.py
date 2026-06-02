"""Shared fixtures for CP6 live feed tests."""
from __future__ import annotations

import struct
import time
from datetime import date
from typing import AsyncIterator

import pytest

from shared.schemas.udcs import FeedSource, InstrumentType, NormalizedTick


# ── NormalizedTick factory ────────────────────────────────────────────────────

def make_index_tick(
    market_id: str = "NIFTY_INDEX",
    ltp: float = 24_000.0,
    volume: int = 0,
    oi: int = 0,
    source_confidence: float = 1.0,
) -> NormalizedTick:
    """Return a valid INDEX NormalizedTick for the given market."""
    tick_sizes = {
        "NIFTY_INDEX": 0.05,
        "BANKNIFTY_INDEX": 0.05,
        "SENSEX_INDEX": 0.01,
    }
    ts = tick_sizes.get(market_id, 0.05)
    return NormalizedTick(
        market_id=market_id,
        instrument_id=f"{market_id}_SPOT",
        instrument_type=InstrumentType.INDEX,
        source_id="feed.dhan_ws",
        strike=ltp,
        expiry=date.today(),
        spot=ltp,
        futures_near=ltp,
        ltp=ltp,
        bid=ltp - ts,
        ask=ltp + ts,
        volume=volume,
        oi=oi,
        delta=1.0,
        gamma=0.0,
        theta=0.0,
        vega=0.0,
        iv=0.20,
        ofi=0.0,
        timestamp_ms=int(time.time() * 1000),
        source=FeedSource.DHAN,
        source_confidence=source_confidence,
        data_flags={},
    )


# ── Dhan binary packet builders ───────────────────────────────────────────────

def build_full_quote_packet(
    seg: int, sec: str, ltp: float, volume: int = 100, oi: int = 50
) -> bytes:
    """Build a minimal Dhan full quote binary packet (response code 15)."""
    buf = bytearray(69)
    buf[0] = 15
    struct.pack_into(">I", buf, 1, seg)
    sec_b = sec.encode("ascii").ljust(8, b"\x00")[:8]
    buf[5:13] = sec_b
    struct.pack_into(">d", buf, 13, ltp)
    # open/high/low/close fields (21–52) left as zero
    struct.pack_into(">q", buf, 53, volume)
    struct.pack_into(">q", buf, 61, oi)
    return bytes(buf)


def build_ticker_packet(seg: int, sec: str, ltp: float) -> bytes:
    """Build a minimal Dhan LTP-only ticker packet (response code 2)."""
    buf = bytearray(21)
    buf[0] = 2
    struct.pack_into(">I", buf, 1, seg)
    sec_b = sec.encode("ascii").ljust(8, b"\x00")[:8]
    buf[5:13] = sec_b
    struct.pack_into(">d", buf, 13, ltp)
    return bytes(buf)


# ── Mock adapter ──────────────────────────────────────────────────────────────

class MockTickAdapter:
    """Replays a fixed list of NormalizedTick objects, then stops."""

    def __init__(self, ticks: list[NormalizedTick]) -> None:
        self._ticks = ticks
        self.disconnect_called = False

    async def stream(self) -> AsyncIterator[NormalizedTick]:
        for tick in self._ticks:
            yield tick

    async def disconnect(self) -> None:
        self.disconnect_called = True
