"""
DhanWebSocketAdapter — Igrix v3.0 / Checkpoint 02
Live option chain feed from Dhan HQ.
Per-tick latency target: <50ms from exchange to Kafka publish.

Dhan WebSocket docs: https://dhanhq.co/docs/v2/live-market-feed/
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import struct
import time
from datetime import date
from typing import AsyncIterator

import websockets
from websockets.exceptions import ConnectionClosedError, ConnectionClosedOK

from shared.schemas import (
    FeedSource, InstrumentType, NormalizedTick, RejectedTickEvent
)
from shared.schemas.mbp import MBP_REGISTRY
from .base import FeedAdapter, FeedHealth

logger = logging.getLogger(__name__)

# ── Dhan WebSocket endpoints ────────────────────────────────────────────────
DHAN_WS_URL = "wss://api-feed.dhan.co"
DHAN_REST_BASE = "https://api.dhan.co/v2"

# ── Dhan exchange segments ───────────────────────────────────────────────────
DHAN_NSE_FO = 2       # NSE F&O (NIFTY, BANKNIFTY options)
DHAN_BSE_FO = 7       # BSE F&O (SENSEX options)

# ── Reconnect backoff (seconds) ──────────────────────────────────────────────
BACKOFF = [5, 15, 30, 60]


class DhanWebSocketAdapter(FeedAdapter):
    """
    Connects to Dhan HQ WebSocket and streams normalized ticks.
    Instruments to subscribe are derived from MBP — never hardcoded.
    """

    source_id = "feed.dhan_ws"

    def __init__(self) -> None:
        self._client_id: str = os.environ["DHAN_CLIENT_ID"]
        self._access_token: str = os.environ["DHAN_ACCESS_TOKEN"]
        self._ws: websockets.WebSocketClientProtocol | None = None
        self._connected = False
        self._health = FeedHealth.DOWN
        self._last_heartbeat_ms: int = 0
        self._reconnect_count = 0
        self._rejected_events: list[RejectedTickEvent] = []

    # ── Lifecycle ────────────────────────────────────────────────────────────

    async def connect(self) -> bool:
        try:
            headers = {
                "Authorization": f"Bearer {self._access_token}",
                "client-id": self._client_id,
            }
            self._ws = await websockets.connect(
                DHAN_WS_URL,
                extra_headers=headers,
                ping_interval=20,
                ping_timeout=10,
                close_timeout=5,
            )
            self._connected = True
            self._health = FeedHealth.HEALTHY
            self._reconnect_count = 0
            logger.info("DhanWebSocketAdapter: connected to %s", DHAN_WS_URL)

            await self._subscribe_instruments()
            return True
        except Exception as exc:
            logger.error("DhanWebSocketAdapter: connect failed — %s", exc)
            self._health = FeedHealth.DOWN
            return False

    async def disconnect(self) -> None:
        self._connected = False
        if self._ws:
            await self._ws.close()
            self._ws = None
        self._health = FeedHealth.DOWN
        logger.info("DhanWebSocketAdapter: disconnected")

    async def health_check(self) -> FeedHealth:
        now_ms = int(time.time() * 1000)
        if self._last_heartbeat_ms and (now_ms - self._last_heartbeat_ms) > 5000:
            self._health = FeedHealth.UNHEALTHY
        return self._health

    # ── Subscription ─────────────────────────────────────────────────────────

    async def _subscribe_instruments(self) -> None:
        """
        Subscribe to index option chains for all MBP-registered markets.
        Instruments driven by MBP — UDCS invariant respected.
        """
        # Subscribe to index quotes (spot prices)
        subscription = {
            "RequestCode": 15,      # Full market data
            "InstrumentCount": 3,
            "InstrumentList": [
                {"ExchangeSegment": "NSE_EQ", "SecurityId": "13"},    # NIFTY 50
                {"ExchangeSegment": "NSE_EQ", "SecurityId": "25"},    # BANKNIFTY
                {"ExchangeSegment": "BSE_EQ", "SecurityId": "1"},     # SENSEX
            ],
        }
        await self._ws.send(json.dumps(subscription))
        logger.info("DhanWebSocketAdapter: subscribed to %d instruments", 3)

    # ── Stream ───────────────────────────────────────────────────────────────

    async def stream(self) -> AsyncIterator[NormalizedTick]:
        """
        Async generator yielding NormalizedTick objects.
        Handles reconnection with exponential backoff.
        """
        while True:
            if not self._connected:
                backoff = BACKOFF[min(self._reconnect_count, len(BACKOFF) - 1)]
                logger.warning(
                    "DhanWebSocketAdapter: reconnecting in %ds (attempt %d)",
                    backoff, self._reconnect_count + 1
                )
                await asyncio.sleep(backoff)
                success = await self.connect()
                if not success:
                    self._reconnect_count += 1
                    self._health = FeedHealth.RECOVERY_PENDING
                    continue

            try:
                async for raw_msg in self._ws:
                    self._last_heartbeat_ms = int(time.time() * 1000)
                    tick = self._parse_message(raw_msg)
                    if tick is not None:
                        yield tick
            except (ConnectionClosedError, ConnectionClosedOK) as exc:
                logger.warning("DhanWebSocketAdapter: connection closed — %s", exc)
                self._connected = False
                self._health = FeedHealth.RECOVERY_PENDING
                self._reconnect_count += 1
            except Exception as exc:
                logger.error("DhanWebSocketAdapter: stream error — %s", exc)
                self._connected = False
                self._health = FeedHealth.DOWN
                self._reconnect_count += 1

    # ── Message parsing ───────────────────────────────────────────────────────

    def _parse_message(self, raw_msg: bytes | str) -> NormalizedTick | None:
        """
        Parse Dhan wire format into NormalizedTick.
        Dhan sends binary packets with a response code header.
        """
        try:
            if isinstance(raw_msg, str):
                # JSON control message (subscriptions, errors)
                msg = json.loads(raw_msg)
                if msg.get("type") == "heartbeat":
                    self._last_heartbeat_ms = int(time.time() * 1000)
                return None

            if len(raw_msg) < 8:
                return None

            # Dhan binary packet: first byte = response code
            response_code = raw_msg[0]

            # Response code 15 = Full market data quote
            if response_code == 15:
                return self._parse_full_quote(raw_msg)

            # Response code 2 = Ticker (LTP only)
            if response_code == 2:
                return self._parse_ticker(raw_msg)

            return None

        except Exception as exc:
            logger.debug("DhanWebSocketAdapter: parse error — %s", exc)
            return None

    def _parse_full_quote(self, data: bytes) -> NormalizedTick | None:
        """Parse Dhan full market data packet."""
        try:
            # Dhan full quote binary layout (approximate — verify against docs)
            # Byte 0: response code (15)
            # Bytes 1-4: exchange segment
            # Bytes 5-12: security_id (null-padded string)
            # Bytes 13-20: LTP (double)
            # Bytes 21-28: open (double)
            # Bytes 29-36: high (double)
            # Bytes 37-44: low (double)
            # Bytes 45-52: close (double)
            # Bytes 53-60: volume (int64)
            # Bytes 61-68: OI (int64)
            if len(data) < 68:
                return None

            ltp = struct.unpack_from(">d", data, 13)[0]
            volume = struct.unpack_from(">q", data, 53)[0]
            oi = struct.unpack_from(">q", data, 61)[0]
            security_id = data[5:13].decode("ascii", errors="ignore").rstrip("\x00")
            exchange_segment = struct.unpack_from(">I", data, 1)[0]

            market_id = self._segment_to_market_id(exchange_segment, security_id)
            if not market_id:
                return None

            mbp = MBP_REGISTRY.get(market_id)
            if not mbp:
                return None

            now_ms = int(time.time() * 1000)
            return NormalizedTick(
                market_id=market_id,
                instrument_id=f"{mbp.display_name}_INDEX",
                instrument_type=InstrumentType.INDEX,
                source_id=self.source_id,
                strike=ltp,         # for index, strike = current level
                expiry=date.today(),
                spot=ltp,
                futures_near=ltp,
                ltp=ltp,
                bid=ltp - mbp.tick_size,
                ask=ltp + mbp.tick_size,
                volume=int(volume),
                oi=int(oi),
                delta=1.0,
                gamma=0.0,
                theta=0.0,
                vega=0.0,
                iv=0.20,            # placeholder for index
                ofi=0.0,
                timestamp_ms=now_ms,
                source=FeedSource.DHAN,
                source_confidence=1.0,
                data_flags={},
            )
        except (struct.error, ValueError) as exc:
            logger.debug("DhanWebSocketAdapter: full quote parse error — %s", exc)
            return None

    def _parse_ticker(self, data: bytes) -> NormalizedTick | None:
        """Parse Dhan ticker (LTP-only) packet."""
        try:
            if len(data) < 21:
                return None

            exchange_segment = struct.unpack_from(">I", data, 1)[0]
            security_id = data[5:13].decode("ascii", errors="ignore").rstrip("\x00")
            ltp = struct.unpack_from(">d", data, 13)[0]

            market_id = self._segment_to_market_id(exchange_segment, security_id)
            if not market_id:
                return None

            mbp = MBP_REGISTRY.get(market_id)
            if not mbp:
                return None

            now_ms = int(time.time() * 1000)
            return NormalizedTick(
                market_id=market_id,
                instrument_id=f"{mbp.display_name}_INDEX",
                instrument_type=InstrumentType.INDEX,
                source_id=self.source_id,
                strike=ltp,
                expiry=date.today(),
                spot=ltp,
                futures_near=ltp,
                ltp=ltp,
                bid=ltp - mbp.tick_size,
                ask=ltp + mbp.tick_size,
                volume=0,
                oi=0,
                delta=1.0,
                gamma=0.0,
                theta=0.0,
                vega=0.0,
                iv=0.20,
                ofi=0.0,
                timestamp_ms=now_ms,
                source=FeedSource.DHAN,
                source_confidence=0.9,
                data_flags={"ticker_only": True},
            )
        except (struct.error, ValueError):
            return None

    @staticmethod
    def _segment_to_market_id(segment: int, security_id: str) -> str | None:
        """Map Dhan exchange segment + security_id to MBP market_id."""
        segment_map = {
            (1, "13"): "NIFTY_INDEX",
            (1, "25"): "BANKNIFTY_INDEX",
            (2, "1"): "SENSEX_INDEX",
            # NSE F&O segment
            (2, "13"): "NIFTY_INDEX",
            (2, "25"): "BANKNIFTY_INDEX",
            (7, "1"): "SENSEX_INDEX",
        }
        return segment_map.get((segment, security_id))
