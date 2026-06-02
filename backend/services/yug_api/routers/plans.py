"""Simple Trade Planner.

Per product directive, the Trade Planner is NOT an institutional terminal.
It answers ONE question: "What kind of market behaviour fits today?"

Endpoints:
  GET  /api/v1/plan/{market}             — all option choices with today's fit
  POST /api/v1/plan/{market}/preview     — opinion on a specific user choice

Internally we still know about straddles, iron condors, etc. — we just don't
overwhelm the user. We show 4 simple choices.
"""
from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel

from ..market_session import MarketClock, SessionState
from ..mbp_registry import get_profile

router = APIRouter(tags=["planner"])

VALID_MARKETS = {"NIFTY_INDEX", "BANKNIFTY_INDEX", "SENSEX_INDEX"}

OPTION_CHOICES = ["BUY_CALL", "BUY_PUT", "RANGE_PLAY", "STAY_OUT"]


# ─────────────────────────────────────────────────────────────────────────────
# GET /plan/{market} — show all 4 choices with today's verdict
#
# Session-aware: planner is OFFLINE outside live hours.  No trades are
# recommended when the market is closed.
# ─────────────────────────────────────────────────────────────────────────────

@router.get("/plan/{market}")
async def get_plan(market: str, request: Request):
    if market not in VALID_MARKETS:
        raise HTTPException(status_code=400, detail=f"Unknown market: {market}")

    state_info = MarketClock.state_info()
    session_state = state_info.state

    if session_state not in (SessionState.LIVE, SessionState.CLOSING_HOUR):
        return _planner_offline(market, state_info)

    umsv = await request.app.state.umsv_store.get(market) or {}
    state = umsv.get("signal_state", "NEUTRAL")
    vol_label = umsv.get("vol_regime_label", "Calm")
    cr_low = float(umsv.get("comfort_range_low", 0))
    cr_high = float(umsv.get("comfort_range_high", 0))
    spot = float(umsv.get("spot", 0))

    profile = get_profile(market)

    return {
        "mode": "active",
        "market": market,
        "market_display": profile.display_name,
        "today_state": state,
        "today_label": _state_label(state),
        "vol_regime": vol_label,
        "comfort_range": {"low": cr_low, "high": cr_high},
        "headline": _headline(state, vol_label, profile.display_name),
        "choices": [_choice_card(c, state, vol_label, profile, spot)
                    for c in OPTION_CHOICES],
        # Per-market sizing context — different lot size per market matters a lot
        "lot_context": {
            "lot_size": profile.lot_size,
            "lot_value_label": profile.lot_value_label(spot) if spot else None,
            "expiry_day": profile.expiry_day,
        },
        "self_check":
            "If you opened this screen out of FOMO, not from a plan — close it. "
            "Yug is here every day.",
        "session_state": session_state.value,
    }


def _planner_offline(market: str, state_info) -> dict:
    """Returned whenever Planner shouldn't be giving live recommendations."""
    state = state_info.state
    mode = "offline"
    message = "Markets are closed. The planner activates when live conditions return."
    if state == SessionState.CALIBRATING:
        mode = "calibrating"
        message = "Live read forming. Planner activates at 9:30 AM IST."
    elif state == SessionState.PRE_OPEN:
        message = "Pre-open auction. Planner activates at 9:15 AM IST."
    elif state in (SessionState.POST_CLOSE, SessionState.EVENING_DIGEST):
        mode = "recap"
        message = "Today's session is closed. Planner returns tomorrow."

    return {
        "mode": mode,
        "market": market,
        "session_state": state.value,
        "state_label": state_info.state_label,
        "message": message,
        "next_open_label": state_info.next_open_label,
    }


# ─────────────────────────────────────────────────────────────────────────────
# POST /plan/{market}/preview — feedback on user's specific choice
# ─────────────────────────────────────────────────────────────────────────────

class PreviewBody(BaseModel):
    choice: Literal["BUY_CALL", "BUY_PUT", "RANGE_PLAY", "STAY_OUT"]
    capital_at_risk: float | None = None


@router.post("/plan/{market}/preview")
async def preview_plan(market: str, body: PreviewBody, request: Request):
    if market not in VALID_MARKETS:
        raise HTTPException(status_code=400, detail=f"Unknown market: {market}")

    umsv = await request.app.state.umsv_store.get(market) or {}
    state = umsv.get("signal_state", "NEUTRAL")
    vol_label = umsv.get("vol_regime_label", "Calm")
    spot = float(umsv.get("spot", 0))
    profile = get_profile(market)

    card = _choice_card(body.choice, state, vol_label, profile, spot)

    # Per-market sizing — uses lot size + spot to evaluate against capital
    sizing_note = None
    if body.capital_at_risk is not None:
        cap = body.capital_at_risk
        lot_value = profile.lot_value(spot) if spot else 0
        if lot_value and cap < lot_value * 0.05:
            sizing_note = f"Capital is well below 1 lot's value ({profile.lot_value_label(spot)})."
        elif lot_value and cap > lot_value * 5:
            sizing_note = f"That's a lot of lots — 1 lot is {profile.lot_value_label(spot)}."
        elif cap > 100_000:
            sizing_note = "Larger than typical retail. Confirm it's intentional."
        elif cap < 2_000:
            sizing_note = "Small size — fine for testing the read."
        else:
            sizing_note = "Sizing looks reasonable for the read."

    return {
        "market": market,
        "choice": body.choice,
        "today_state": state,
        "verdict": card,
        "sizing_note": sizing_note,
        "opinion": _opinion(body.choice, state, vol_label),
        "watch_outs": _watch_outs(body.choice, state, vol_label, profile),
        # Per-market context for client display
        "lot_context": {
            "lot_size": profile.lot_size,
            "lot_value_label": profile.lot_value_label(spot) if spot else None,
        },
    }


# ─────────────────────────────────────────────────────────────────────────────
# Card builders
# ─────────────────────────────────────────────────────────────────────────────

def _state_label(state: str) -> str:
    return {
        "BULLISH": "Today leans up", "BEARISH": "Today leans down",
        "NEUTRAL": "Range day", "STAND_ASIDE": "Mixed signals — sit out",
    }.get(state, "Measured day")


def _headline(state: str, vol: str, market_display: str = "the market") -> str:
    if state == "STAND_ASIDE":
        return f"{market_display} is not in a clear read. Patience pays."
    base = {
        "BULLISH":  f"{market_display} favours buying directional upside today.",
        "BEARISH":  f"{market_display} favours buying directional downside today.",
        "NEUTRAL":  f"{market_display} favours range plays — sell premium, not direction.",
    }.get(state, "Stay measured.")
    if vol in ("Choppy", "Unstable"):
        base += " Volatility is elevated — keep size controlled."
    return base


def _choice_card(choice: str, state: str, vol: str,
                 profile=None, spot: float = 0) -> dict:
    label = {
        "BUY_CALL":    "Buy Call (CE) — bet on up move",
        "BUY_PUT":     "Buy Put (PE) — bet on down move",
        "RANGE_PLAY":  "Range play — sell premium",
        "STAY_OUT":    "Stay out — no position today",
    }[choice]

    fit, fit_label, risk = _score(choice, state, vol, profile)

    card = {
        "choice": choice,
        "label": label,
        "fit_score": fit,
        "fit_label": fit_label,
        "risk_scale": risk,
        "risk_label": _risk_label(risk),
        "how_it_fits_today": _fit_explanation(choice, state, vol, profile),
        "where_to_be_careful": _watch_outs(choice, state, vol, profile),
    }
    # Per-market sizing hint on directional choices
    if profile and spot and choice in ("BUY_CALL", "BUY_PUT", "RANGE_PLAY"):
        card["lot_note"] = profile.lot_value_label(spot)
    return card


def _score(choice: str, state: str, vol: str, profile=None) -> tuple[int, str, int]:
    """Per-market-aware risk + fit scoring.

    Risk is adjusted by the MBP's typical IV: BANKNIFTY (high IV) scores
    +1 risk on all directional plays vs NIFTY/SENSEX.  This makes the same
    "Buy Call" feel measurably riskier on BANKNIFTY than on SENSEX.
    """
    fit_grid = {
        "BUY_CALL":    {"BULLISH": 5, "NEUTRAL": 2, "BEARISH": 1, "STAND_ASIDE": 1},
        "BUY_PUT":     {"BULLISH": 1, "NEUTRAL": 2, "BEARISH": 5, "STAND_ASIDE": 1},
        "RANGE_PLAY":  {"BULLISH": 2, "NEUTRAL": 5, "BEARISH": 2, "STAND_ASIDE": 2},
        "STAY_OUT":    {"BULLISH": 2, "NEUTRAL": 3, "BEARISH": 2, "STAND_ASIDE": 5},
    }
    fit = fit_grid[choice].get(state, 3)

    risk_base = {"BUY_CALL": 4, "BUY_PUT": 4, "RANGE_PLAY": 3, "STAY_OUT": 1}[choice]
    if vol == "Unstable":
        risk_base = min(5, risk_base + 1)
    if vol == "Calm" and choice != "STAY_OUT":
        risk_base = max(1, risk_base - 1)

    # Per-market IV modulation — markets with higher baseline IV are inherently
    # higher-risk for directional buyers.
    if profile is not None and choice != "STAY_OUT":
        if profile.typical_iv_pct > 16:
            risk_base = min(5, risk_base + 1)
        elif profile.typical_iv_pct < 13:
            risk_base = max(1, risk_base - 0)  # neutral — already low

    fit_label = {5: "Strong fit", 4: "Good fit", 3: "Mixed",
                 2: "Weak fit", 1: "Poor fit"}[fit]
    return fit, fit_label, risk_base


def _risk_label(risk: int) -> str:
    return {1: "Very low", 2: "Low", 3: "Moderate",
            4: "High", 5: "Very high"}.get(risk, "Moderate")


def _fit_explanation(choice: str, state: str, vol: str, profile=None) -> str:
    if choice == "STAY_OUT":
        if state == "STAND_ASIDE":
            return "Today's read is unclear. Staying out is the highest-fit choice."
        return "Always a valid choice. There's no penalty for waiting."

    if choice == "BUY_CALL":
        return {
            "BULLISH":     "Today leans up and volatility is calm — a clean directional bet.",
            "NEUTRAL":     "No directional edge today. Calls will fight time decay.",
            "BEARISH":     "Trade is against today's read. Edge is low.",
            "STAND_ASIDE": "Today's signal is unclear. Direction bets are not favoured.",
        }.get(state, "")

    if choice == "BUY_PUT":
        return {
            "BULLISH":     "Trade is against today's read. Edge is low.",
            "NEUTRAL":     "No directional edge today. Puts will fight time decay.",
            "BEARISH":     "Today leans down — a directionally aligned bet.",
            "STAND_ASIDE": "Today's signal is unclear. Direction bets are not favoured.",
        }.get(state, "")

    if choice == "RANGE_PLAY":
        return {
            "BULLISH":     "Range plays may underperform if the up move accelerates.",
            "NEUTRAL":     "Today's range is well-defined — strong fit for premium-selling.",
            "BEARISH":     "Range plays may underperform if sellers press.",
            "STAND_ASIDE": "Volatility could expand suddenly — range plays carry tail risk.",
        }.get(state, "")
    return ""


def _watch_outs(choice: str, state: str, vol: str, profile=None) -> list[str]:
    if choice == "STAY_OUT":
        return ["No watch-outs — you're not in the market."]

    out = []
    if vol == "Unstable":
        out.append("Volatility is unstable — options can re-price faster than the index.")
    if state == "STAND_ASIDE":
        out.append("Today's read is Stand Aside — Yug doesn't see edge for any direction.")

    # Per-market caution lines
    if profile is not None:
        if profile.market_id == "BANKNIFTY_INDEX":
            out.append("Bank Nifty premiums are 2–4× Nifty for similar moves — keep size honest.")
        elif profile.market_id == "SENSEX_INDEX":
            out.append("Sensex liquidity is thinner than Nifty — slippage on big lots is real.")
        elif profile.market_id == "NIFTY_INDEX" and choice == "RANGE_PLAY":
            out.append("Nifty range plays work best on calm days — confirm vol stays low.")

    if choice in ("BUY_CALL", "BUY_PUT"):
        out.append("Time decay accelerates after 11 AM — directional bets need movement soon.")
        out.append("Avoid OTM strikes if movement is slow; ATM holds value better.")
    elif choice == "RANGE_PLAY":
        out.append("If price breaks the comfort range, exit fast — losses compound.")
        out.append("Don't sell premium into rising volatility — wait for it to settle.")

    return out[:3]


def _opinion(choice: str, state: str, vol: str) -> str:
    if choice == "STAY_OUT":
        return "Always a respectable choice. Many of Yug's best days are sit-outs."

    aligned = (
        (choice == "BUY_CALL" and state == "BULLISH") or
        (choice == "BUY_PUT" and state == "BEARISH") or
        (choice == "RANGE_PLAY" and state == "NEUTRAL")
    )
    if state == "STAND_ASIDE":
        return "Yug would gently suggest staying out today — but you know your edge."
    if aligned:
        return "This choice aligns with today's read. Keep size honest."
    return "This choice goes against today's read. If you act, make it small."
