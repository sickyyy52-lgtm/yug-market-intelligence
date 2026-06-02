"""GET /api/v1/market/clock — single source of truth for session state.

Public (no auth required) so the frontend can call it before login and
during the loading shell.  Cached client-side for 30 seconds.
"""
from __future__ import annotations

from dataclasses import asdict

from fastapi import APIRouter, Request

from ..cross_market import analyze_from_store
from ..market_session import MarketClock

router = APIRouter(tags=["market"])


@router.get("/market/clock", summary="Current market session state")
async def get_market_clock():
    """Returns the full session state.  Cheap and safe to call.

    Frontend uses this to decide:
      - which mode shell to render (Live / Weekend / Holiday / Closed / Calibrating)
      - what to show in the always-visible header chip
      - whether to enable interactive features (Planner)
    """
    return MarketClock.state_info().to_dict()


@router.get("/market/state-only", summary="Just the state enum (extra-light)")
async def get_market_state():
    """Lightweight endpoint for high-frequency polling — returns only state + label."""
    state = MarketClock.current_state()
    return {
        "state": state.value,
        "is_live_facing": MarketClock.is_live_facing(),
        "allows_writes": MarketClock.allows_signal_write(),
    }


@router.get("/market/alignment", summary="Cross-market alignment (CP5)")
async def get_market_alignment(request: Request):
    """Returns whether NIFTY/BANKNIFTY/SENSEX are aligned, diverging, or mixed.

    Used by the frontend to render the cross-market chip on every screen.
    Public (no auth) — same as /market/clock.
    """
    result = await analyze_from_store(request.app.state.umsv_store)
    return asdict(result)
