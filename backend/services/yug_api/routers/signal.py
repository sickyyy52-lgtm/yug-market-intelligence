"""Signal routes — current UMSV state, why-bullets, comfort range.

All endpoints require JWT auth (Bearer token).
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request, Response

from ..analytics import track
from ..auth.dependencies import JWTClaims, get_current_user
from ..middleware.rate_limit import enforce_rate_limit

router = APIRouter(prefix="/signal", tags=["signal"])

_VALID_MARKETS = {"NIFTY_INDEX", "BANKNIFTY_INDEX", "SENSEX_INDEX"}


def _check_market(market_id: str) -> None:
    if market_id not in _VALID_MARKETS:
        raise HTTPException(status_code=400, detail=f"Unknown market_id: {market_id}. Valid: {sorted(_VALID_MARKETS)}")


@router.get("/{market_id}")
async def get_signal(
    market_id: str,
    request: Request,
    response: Response,
    claims: JWTClaims = Depends(get_current_user),
):
    """Full UMSV snapshot for a market."""
    _check_market(market_id)
    await enforce_rate_limit(request, response, tier=claims.tier, endpoint="signal", subject=claims.sub)

    data = await request.app.state.umsv_store.get(market_id)
    if not data:
        raise HTTPException(status_code=503, detail="UMSV not yet available for this market")
    await track("signal_viewed", claims.sub, request.app.state.redis)
    return data


@router.get("/{market_id}/why")
async def get_signal_why(
    market_id: str,
    request: Request,
    response: Response,
    claims: JWTClaims = Depends(get_current_user),
):
    """Why-bullets and best_approach for the current signal."""
    _check_market(market_id)
    await enforce_rate_limit(request, response, tier=claims.tier, endpoint="signal", subject=claims.sub)

    data = await request.app.state.umsv_store.get(market_id)
    if not data:
        raise HTTPException(status_code=503, detail="UMSV not yet available")
    return {
        "market_id": market_id,
        "signal_state": data.get("signal_state"),
        "why_bullets": data.get("why_bullets", []),
        "best_approach": data.get("best_approach", ""),
        "timestamp_ms": data.get("timestamp_ms"),
    }


@router.get("/{market_id}/range")
async def get_comfort_range(
    market_id: str,
    request: Request,
    response: Response,
    claims: JWTClaims = Depends(get_current_user),
):
    """Comfort range bounds and spot for the market."""
    _check_market(market_id)
    await enforce_rate_limit(request, response, tier=claims.tier, endpoint="signal", subject=claims.sub)

    data = await request.app.state.umsv_store.get(market_id)
    if not data:
        raise HTTPException(status_code=503, detail="UMSV not yet available")
    return {
        "market_id": market_id,
        "spot": data.get("spot"),
        "comfort_range_low": data.get("comfort_range_low"),
        "comfort_range_high": data.get("comfort_range_high"),
        "timestamp_ms": data.get("timestamp_ms"),
    }


@router.get("")
async def get_all_signals(
    request: Request,
    response: Response,
    claims: JWTClaims = Depends(get_current_user),
):
    """Snapshot for all three markets — used by multi-market alignment check."""
    await enforce_rate_limit(request, response, tier=claims.tier, endpoint="signal", subject=claims.sub)

    result = {}
    for market_id in _VALID_MARKETS:
        data = await request.app.state.umsv_store.get(market_id)
        if data:
            result[market_id] = {
                "signal_state": data.get("signal_state"),
                "signal_strength_bucket": data.get("signal_strength_bucket"),
                "spot": data.get("spot"),
                "timestamp_ms": data.get("timestamp_ms"),
            }
    return result
