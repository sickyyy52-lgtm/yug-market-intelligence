"""WebSocket connection manager — subscription-based UMSV push.

Client sends a subscription message after connect:
  {"action": "subscribe", "markets": ["NIFTY_INDEX", "BANKNIFTY_INDEX"]}

Server pushes on each UMSV update:
  {
    "type": "umsv_update",
    "market_id": "NIFTY_INDEX",
    "timestamp_ms": 1715179200000,
    "signal_state": "BULLISH",
    "signal_strength": "STRONG",
    "spot": 24712.45,
    "comfort_range": {"lower": 24650, "upper": 24820},
    "why_bullets": [...],
    "best_approach": "..."
  }

Server sends a heartbeat every 30 seconds:
  {"type": "heartbeat", "timestamp_ms": ...}

Architecture:
  UMSV computed once per tick per market → Redis → all subscribed users
  O(1) compute regardless of user count.
"""
from __future__ import annotations

import asyncio
import json
import logging
import time
from collections import defaultdict

from fastapi import WebSocket, WebSocketDisconnect

log = logging.getLogger(__name__)

_HEARTBEAT_INTERVAL = 30  # seconds
_PUSH_INTERVAL = 2         # seconds between UMSV pushes


class WebSocketSession:
    """Tracks one connected WebSocket client with their subscribed markets."""
    def __init__(self, ws: WebSocket, user_id: str, tier: str) -> None:
        self.ws = ws
        self.user_id = user_id
        self.tier = tier
        self.markets: set[str] = set()
        self.connected_at = time.time()


class WebSocketManager:
    _VALID_MARKETS = {"NIFTY_INDEX", "BANKNIFTY_INDEX", "SENSEX_INDEX"}

    def __init__(self) -> None:
        # market_id → list of sessions subscribed to it
        self._subscriptions: dict[str, list[WebSocketSession]] = defaultdict(list)
        # user_id → list of sessions (for WS limit enforcement)
        self._user_sessions: dict[str, list[WebSocketSession]] = defaultdict(list)

    def connection_count(self, user_id: str) -> int:
        return len(self._user_sessions.get(user_id, []))

    async def connect(self, ws: WebSocket, user_id: str, tier: str) -> WebSocketSession:
        await ws.accept()
        session = WebSocketSession(ws, user_id, tier)
        self._user_sessions[user_id].append(session)
        log.debug("WS connected: user=%s tier=%s", user_id, tier)
        return session

    def _subscribe(self, session: WebSocketSession, markets: list[str]) -> list[str]:
        """Subscribe session to requested markets. Returns list of accepted markets."""
        accepted = []
        for market in markets:
            if market not in self._VALID_MARKETS:
                continue
            if session not in self._subscriptions[market]:
                self._subscriptions[market].append(session)
            session.markets.add(market)
            accepted.append(market)
        return accepted

    def disconnect(self, session: WebSocketSession) -> None:
        for market in list(session.markets):
            subs = self._subscriptions.get(market, [])
            if session in subs:
                subs.remove(session)
        user_sessions = self._user_sessions.get(session.user_id, [])
        if session in user_sessions:
            user_sessions.remove(session)
        log.debug("WS disconnected: user=%s", session.user_id)

    async def handle(self, session: WebSocketSession, umsv_store) -> None:
        """Main WebSocket session loop — handles subscription and pushes UMSV."""
        # Send welcome
        await self._send(session, {
            "type": "connected",
            "message": "Send {\"action\": \"subscribe\", \"markets\": [\"NIFTY_INDEX\"]} to start.",
        })

        push_task = asyncio.create_task(self._push_loop(session, umsv_store))
        heartbeat_task = asyncio.create_task(self._heartbeat_loop(session))

        try:
            while True:
                raw = await session.ws.receive_text()
                await self._handle_message(session, raw)
        except WebSocketDisconnect:
            pass
        except Exception:
            log.exception("WS session error for user=%s", session.user_id)
        finally:
            push_task.cancel()
            heartbeat_task.cancel()
            self.disconnect(session)

    async def _handle_message(self, session: WebSocketSession, raw: str) -> None:
        try:
            msg = json.loads(raw)
        except json.JSONDecodeError:
            await self._send(session, {"type": "error", "detail": "Invalid JSON"})
            return

        action = msg.get("action")
        if action == "subscribe":
            markets = msg.get("markets", [])
            accepted = self._subscribe(session, markets)
            await self._send(session, {"type": "subscribed", "markets": accepted})
        elif action == "unsubscribe":
            markets = msg.get("markets", [])
            for market in markets:
                session.markets.discard(market)
                subs = self._subscriptions.get(market, [])
                if session in subs:
                    subs.remove(session)
            await self._send(session, {"type": "unsubscribed", "markets": markets})
        elif action == "ping":
            await self._send(session, {"type": "pong", "timestamp_ms": int(time.time() * 1000)})
        else:
            await self._send(session, {"type": "error", "detail": f"Unknown action: {action}"})

    async def _push_loop(self, session: WebSocketSession, umsv_store) -> None:
        """Continuously push UMSV updates to the client for subscribed markets."""
        while True:
            await asyncio.sleep(_PUSH_INTERVAL)
            for market in list(session.markets):
                try:
                    data = await umsv_store.get(market)
                    if data:
                        await self._send(session, _format_push(market, data))
                except Exception:
                    log.exception("Push failed for user=%s market=%s", session.user_id, market)

    async def _heartbeat_loop(self, session: WebSocketSession) -> None:
        while True:
            await asyncio.sleep(_HEARTBEAT_INTERVAL)
            await self._send(session, {"type": "heartbeat", "timestamp_ms": int(time.time() * 1000)})

    @staticmethod
    async def _send(session: WebSocketSession, payload: dict) -> None:
        try:
            await session.ws.send_text(json.dumps(payload))
        except Exception:
            pass  # will be caught by receive_text() on next iteration

    async def broadcast(self, market_id: str, data: dict) -> None:
        """Broadcast a UMSV update to all sessions subscribed to market_id."""
        payload = json.dumps(_format_push(market_id, data))
        dead: list[WebSocketSession] = []
        for session in list(self._subscriptions.get(market_id, [])):
            try:
                await session.ws.send_text(payload)
            except Exception:
                dead.append(session)
        for session in dead:
            self.disconnect(session)

    @property
    def total_connections(self) -> int:
        return sum(len(v) for v in self._user_sessions.values())


def _format_push(market_id: str, umsv: dict) -> dict:
    return {
        "type": "umsv_update",
        "market_id": market_id,
        "timestamp_ms": umsv.get("timestamp_ms", int(time.time() * 1000)),
        "signal_state": umsv.get("signal_state"),
        "signal_strength": umsv.get("signal_strength_bucket"),
        "strength_dots": umsv.get("strength_dots"),
        "spot": umsv.get("spot"),
        "spot_change_pct": umsv.get("spot_change_pct"),
        "comfort_range": {
            "lower": umsv.get("comfort_range_low"),
            "upper": umsv.get("comfort_range_high"),
        },
        "why_bullets": umsv.get("why_bullets", []),
        "best_approach": umsv.get("best_approach", ""),
        "vol_regime_label": umsv.get("vol_regime_label", "normal"),
        "is_stub": umsv.get("is_stub", False),
    }
