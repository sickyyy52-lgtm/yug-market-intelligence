"""
DhanFeedConsumer — live tick bridge: Dhan WebSocket → ChainBuffer.

CP6 scope:
  · Opens a persistent Dhan HQ WebSocket connection with exponential-backoff reconnect
  · Parses binary index quotes (response codes 15 + 2) into NormalizedTick
  · Routes each tick to the correct per-market ChainBuffer
  · Calls feed_health.mark_tick() so upstream silence is detectable within 60 s
  · Is asyncio.Task-cancellation-safe: cancel() → graceful WS close

Start condition: DHAN_CLIENT_ID env var must be set (production only).
Development: DhanFeedConsumer is NOT started; dev_seeder handles synthetic data.

For tests, inject a mock adapter via the constructor — no real credentials needed.
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import struct
import time
from collections import Counter
from datetime import date
from typing import AsyncIterator, Protocol, runtime_checkable

import websockets
from websockets.exceptions import ConnectionClosedError, ConnectionClosedOK

from shared.schemas.udcs import FeedSource, InstrumentType, NormalizedTick
from shared.schemas.mbp import MBP_REGISTRY

from . import dhan_token_store
from .feed_health import mark_tick as fh_mark_tick

log = logging.getLogger(__name__)

# ── Wire constants ────────────────────────────────────────────────────────────
_DHAN_WS_URL = "wss://api-feed.dhan.co"
_BACKOFF_SEC: list[int] = [5, 15, 30, 60]

# Dhan (exchange_segment_int, security_id_str) → market_id
_SEGMENT_MAP: dict[tuple[int, str], str] = {
    (1, "13"):  "NIFTY_INDEX",
    (1, "25"):  "BANKNIFTY_INDEX",
    (2, "1"):   "SENSEX_INDEX",
    (2, "13"):  "NIFTY_INDEX",
    (2, "25"):  "BANKNIFTY_INDEX",
    (7, "1"):   "SENSEX_INDEX",
}


# ── Adapter protocol (allows test injection) ─────────────────────────────────
@runtime_checkable
class TickAdapter(Protocol):
    def stream(self) -> AsyncIterator[NormalizedTick]: ...
    async def disconnect(self) -> None: ...


# ── Binary parser (public — tested directly) ─────────────────────────────────

def parse_dhan_message(raw: bytes | str) -> NormalizedTick | None:
    """Parse one Dhan WS frame into a NormalizedTick, or None to skip.

    Handles:
      · str  — JSON control messages (heartbeat, subscription ack) → None
      · bytes, code 15 — full market data quote
      · bytes, code 2  — LTP-only ticker
    """
    if isinstance(raw, str):
        return None
    if len(raw) < 8:
        return None
    code = raw[0]
    if code == 15:
        return _parse_full_quote(raw)
    if code == 2:
        return _parse_ticker(raw)
    return None


def _parse_full_quote(data: bytes) -> NormalizedTick | None:
    """Full market data packet (response code 15).

    Dhan binary layout (big-endian):
      byte  0        : response code (15)
      bytes 1–4      : exchange segment (uint32)
      bytes 5–12     : security_id (null-padded ASCII)
      bytes 13–20    : LTP (float64)
      bytes 21–28    : open  (float64)
      bytes 29–36    : high  (float64)
      bytes 37–44    : low   (float64)
      bytes 45–52    : close (float64)
      bytes 53–60    : volume (int64)
      bytes 61–68    : OI    (int64)
    """
    if len(data) < 69:
        return None
    try:
        seg = struct.unpack_from(">I", data, 1)[0]
        sec = data[5:13].decode("ascii", errors="ignore").rstrip("\x00")
        ltp = struct.unpack_from(">d", data, 13)[0]
        volume = int(struct.unpack_from(">q", data, 53)[0])
        oi = int(struct.unpack_from(">q", data, 61)[0])
        return _build_tick(seg, sec, ltp, volume, oi, source_confidence=1.0)
    except (struct.error, ValueError):
        return None


def _parse_ticker(data: bytes) -> NormalizedTick | None:
    """LTP-only ticker packet (response code 2).

    Layout:
      byte  0        : response code (2)
      bytes 1–4      : exchange segment (uint32)
      bytes 5–12     : security_id (null-padded ASCII)
      bytes 13–20    : LTP (float64)
    """
    if len(data) < 21:
        return None
    try:
        seg = struct.unpack_from(">I", data, 1)[0]
        sec = data[5:13].decode("ascii", errors="ignore").rstrip("\x00")
        ltp = struct.unpack_from(">d", data, 13)[0]
        return _build_tick(seg, sec, ltp, 0, 0, source_confidence=0.9)
    except (struct.error, ValueError):
        return None


def _build_tick(
    seg: int, sec: str, ltp: float, volume: int, oi: int, source_confidence: float
) -> NormalizedTick | None:
    market_id = _SEGMENT_MAP.get((seg, sec))
    if not market_id:
        return None
    mbp = MBP_REGISTRY.get(market_id)
    if not mbp:
        return None
    try:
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
            bid=ltp - mbp.tick_size,
            ask=ltp + mbp.tick_size,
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
    except Exception:
        return None


# ── Live Dhan WS adapter (production only) ───────────────────────────────────

class _DhanWSAdapter:
    """Persistent Dhan HQ WebSocket connection with auto-reconnect.

    Never instantiated in tests — the consumer accepts a mock via constructor.
    Requires DHAN_CLIENT_ID and DHAN_ACCESS_TOKEN in the environment.
    """

    def __init__(self) -> None:
        self._client_id: str = os.environ["DHAN_CLIENT_ID"]
        self._ws: websockets.WebSocketClientProtocol | None = None
        self._reconnect_count: int = 0

    async def _current_token(self) -> str | None:
        """Read the latest token from Redis (CP6.5 hot-rotation) on every connect."""
        return await dhan_token_store.get_token()

    async def _connect(self) -> bool:
        token = await self._current_token()
        if not token:
            log.warning(
                "dhan_feed: no access token available — system will stay in "
                "FEED_UNAVAILABLE until /admin/dhan/token is called"
            )
            return False
        try:
            self._ws = await websockets.connect(
                _DHAN_WS_URL,
                extra_headers={
                    "Authorization": f"Bearer {token}",
                    "client-id": self._client_id,
                },
                ping_interval=20,
                ping_timeout=10,
                close_timeout=5,
            )
            await self._subscribe()
            self._reconnect_count = 0
            log.info("dhan_feed: connected to %s", _DHAN_WS_URL)
            return True
        except Exception as exc:
            log.error("dhan_feed: connect failed — %s", exc)
            return False

    async def _subscribe(self) -> None:
        """Subscribe to NIFTY, BANKNIFTY, SENSEX index quotes."""
        payload = {
            "RequestCode": 15,
            "InstrumentCount": 3,
            "InstrumentList": [
                {"ExchangeSegment": "NSE_EQ", "SecurityId": "13"},
                {"ExchangeSegment": "NSE_EQ", "SecurityId": "25"},
                {"ExchangeSegment": "BSE_EQ", "SecurityId": "1"},
            ],
        }
        await self._ws.send(json.dumps(payload))
        log.info("dhan_feed: subscribed to NIFTY / BANKNIFTY / SENSEX index quotes")

    async def stream(self) -> AsyncIterator[NormalizedTick]:
        """Async generator: yields NormalizedTick forever, reconnecting as needed."""
        # First connect — immediate, no backoff
        if self._ws is None:
            await self._connect()

        while True:
            if self._ws is None:
                backoff = _BACKOFF_SEC[min(self._reconnect_count, len(_BACKOFF_SEC) - 1)]
                log.warning(
                    "dhan_feed: reconnect in %ds (attempt %d)",
                    backoff, self._reconnect_count + 1,
                )
                await asyncio.sleep(backoff)
                connected = await self._connect()
                if not connected:
                    self._reconnect_count += 1
                    continue

            try:
                async for raw in self._ws:
                    tick = parse_dhan_message(raw)
                    if tick is not None:
                        yield tick
            except asyncio.CancelledError:
                await self.disconnect()
                raise
            except (ConnectionClosedError, ConnectionClosedOK) as exc:
                log.warning("dhan_feed: connection closed — %s", exc)
                self._ws = None
                self._reconnect_count += 1
            except Exception as exc:
                log.error("dhan_feed: stream error — %s", exc)
                self._ws = None
                self._reconnect_count += 1

    async def disconnect(self) -> None:
        if self._ws:
            try:
                await self._ws.close()
            except Exception:
                pass
            self._ws = None
        log.info("dhan_feed: disconnected")

    async def request_reconnect(self) -> None:
        """Force a fresh WS handshake on the next iteration of stream().

        Called by the admin rotate-token endpoint so the new token is picked up
        without restarting the process. The stream() loop sees self._ws is None
        and immediately tries to reconnect.
        """
        await self.disconnect()
        log.info("dhan_feed: reconnect requested — will rehandshake with current token")


# ── Consumer ─────────────────────────────────────────────────────────────────

class DhanFeedConsumer:
    """Routes live Dhan ticks into ChainBuffer and the feed-health monitor.

    Designed to run as an asyncio.Task — cancellation is handled cleanly.

    Usage (production)::

        consumer = DhanFeedConsumer()
        task = asyncio.create_task(consumer.run())
        # ... on shutdown:
        task.cancel()
        await task  # CancelledError suppressed in lifespan cleanup

    Usage (tests)::

        async def _fake_stream():
            yield build_tick("NIFTY_INDEX", ltp=24000.0)

        class MockAdapter:
            def stream(self): return _fake_stream()
            async def disconnect(self): pass

        consumer = DhanFeedConsumer(adapter=MockAdapter())
        await consumer.run()
    """

    def __init__(self, adapter: TickAdapter | None = None) -> None:
        self._adapter: TickAdapter | None = adapter
        self._ticks_ingested: int = 0
        self._ticks_per_market: Counter[str] = Counter()

    async def run(self) -> None:
        """Stream ticks forever. Stops when the task is cancelled."""
        from ..igrix_ingestor.chain_buffer import get_buffer

        if self._adapter is None:
            self._adapter = _DhanWSAdapter()

        try:
            async for tick in self._adapter.stream():
                buf = get_buffer(tick.market_id)
                buf.ingest(tick)
                self._ticks_ingested += 1
                self._ticks_per_market[tick.market_id] += 1
                await fh_mark_tick(tick.market_id)
        except asyncio.CancelledError:
            if hasattr(self._adapter, "disconnect"):
                await self._adapter.disconnect()
            raise

    def stats(self) -> dict[str, object]:
        """Diagnostic snapshot — safe to call at any time."""
        return {
            "ticks_ingested": self._ticks_ingested,
            "by_market": dict(self._ticks_per_market),
        }

    async def request_reconnect(self) -> None:
        """Trigger a WS reconnect so a freshly-rotated token is picked up.

        Called by the admin rotate-token endpoint. No-op if no adapter is
        attached yet (e.g. consumer hasn't started running).
        """
        if self._adapter is not None and hasattr(self._adapter, "request_reconnect"):
            await self._adapter.request_reconnect()


# ── Helpers used by main.py ───────────────────────────────────────────────────

def is_live_feed_enabled() -> bool:
    """True when DHAN_CLIENT_ID is present — i.e., production mode."""
    return bool(os.getenv("DHAN_CLIENT_ID"))
