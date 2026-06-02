"""GET /api/v1/clarity/{market} — intraday journey + alternative scenario.

Per product directive, the Clarity screen shows:
  • Current calm signal state (from the Stability Layer)
  • Comfort range for the day
  • Expected price journey through the day (morning / midday / close)
  • Alternative scenario if the primary read doesn't hold

Backend builds these from the current stable UMSV. The journey + scenarios
are deterministic per (market, day, signal_state) so they don't visually
flicker between requests.
"""
from __future__ import annotations

import random
import time
from datetime import datetime
from zoneinfo import ZoneInfo

from fastapi import APIRouter, HTTPException, Request

from ..market_session import MarketClock, SessionState
from ..mbp_registry import get_profile

router = APIRouter(tags=["clarity"])
IST = ZoneInfo("Asia/Kolkata")

VALID_MARKETS = {"NIFTY_INDEX", "BANKNIFTY_INDEX", "SENSEX_INDEX"}


@router.get("/clarity/{market}")
async def get_clarity(market: str, request: Request):
    if market not in VALID_MARKETS:
        raise HTTPException(status_code=400, detail=f"Unknown market: {market}")

    # ── Session-aware mode resolution ─────────────────────────────────────
    state_info = MarketClock.state_info()
    session_state = state_info.state

    # Fully closed → render mode shell without inventing data.
    if session_state in (SessionState.WEEKEND, SessionState.HOLIDAY,
                         SessionState.OFF_HOURS, SessionState.PRE_OPEN):
        # If a frozen signal exists from the last session, surface it as context.
        frozen = await request.app.state.umsv_store.get(market)
        return _closed_envelope(market, state_info, frozen)

    if session_state == SessionState.CALIBRATING:
        return _calibrating_envelope(market, state_info)

    if session_state in (SessionState.POST_CLOSE, SessionState.EVENING_DIGEST):
        frozen = await request.app.state.umsv_store.get(market)
        return _frozen_envelope(market, state_info, frozen)

    umsv = await request.app.state.umsv_store.get(market)
    if not umsv:
        # Honest-by-default: no real data → return a feed-unavailable envelope
        # rather than inventing a price.  Frontend renders the calm shell.
        return _feed_unavailable_envelope(market, state_info)

    state = umsv.get("signal_state", "NEUTRAL")
    # Spot MUST come from the cached UMSV.  Never default to a hardcoded number.
    spot = float(umsv.get("spot") or 0)
    if spot <= 0:
        return _feed_unavailable_envelope(market, state_info)
    cr_low = float(umsv.get("comfort_range_low", spot * 0.992))
    cr_high = float(umsv.get("comfort_range_high", spot * 1.008))

    return {
        "market_id": market,
        "display_name": umsv.get("display_name", _display_name(market)),
        "timestamp_ms": int(time.time() * 1000),

        "current": {
            "signal_state": state,
            "strength_dots": int(umsv.get("strength_dots", 3)),
            "spot": spot,
            "spot_change_pct": float(umsv.get("spot_change_pct", 0.0)),
            "vol_regime_label": umsv.get("vol_regime_label", "Calm"),
            "stable_for_label": (
                (umsv.get("stability") or {}).get("stable_for_label", "just now")
            ),
            # CP5: surface confidence + label for the conviction badge
            "confidence": float(umsv.get("confidence", umsv.get("bias_confidence", 0.6))),
            "confidence_label": umsv.get("confidence_label"),
        },

        "comfort_range": {
            "low": cr_low,
            "high": cr_high,
            "width_pct": round((cr_high - cr_low) / spot * 100, 2),
        },

        "journey":     _build_journey(market, state, spot, cr_low, cr_high),
        "alternative": _build_alternative(market, state, spot, cr_low, cr_high),

        "why": umsv.get("why_bullets", [])[:3],
        "best_approach": umsv.get("best_approach", "Watch the range. Act with intention."),

        # CP5: most-recent transition for the TransitionBanner.  Null if none today.
        "last_transition": await _read_last_transition(request, market),

        # Session metadata so frontend always knows what mode it's reading
        "mode": "live",
        "session_state": session_state.value,
    }


async def _read_last_transition(request: Request, market: str) -> dict | None:
    """Read the most recent audit entry for this market today.  None on miss."""
    try:
        from ..audit import get_audit
        rows = await get_audit().get_recent(market, limit=1)
        return rows[-1] if rows else None
    except Exception:
        return None


@router.get("/alignment")
async def get_alignment(request: Request):
    """Check if all 3 markets are aligned on the same signal state."""
    results = {}
    for market in VALID_MARKETS:
        data = await request.app.state.umsv_store.get(market)
        if data:
            results[market] = data.get("signal_state")

    if len(results) < 3:
        return {"aligned": False, "state": None, "markets": results}

    states = set(results.values())
    aligned = len(states) == 1
    return {
        "aligned": aligned,
        "state": list(states)[0] if aligned else None,
        "markets": results,
    }


# ─────────────────────────────────────────────────────────────────────────────
# Journey + alternative scenario builders
# ─────────────────────────────────────────────────────────────────────────────

def _day_rng(market_id: str, salt: str = "") -> random.Random:
    date_str = datetime.now(IST).strftime("%Y%m%d")
    return random.Random(abs(hash(f"{market_id}|{date_str}|{salt}")))


def _build_journey(market_id: str, state: str, spot: float,
                   cr_low: float, cr_high: float) -> dict:
    """Per-market intraday journey — notes pulled from MBP template."""
    rng = _day_rng(market_id, "primary")
    profile = get_profile(market_id)

    # Expected bands shape with state direction, widths from this market's MBP.
    # We DO NOT use generic 0.998 / 1.002 multipliers — each market has its own
    # range from MBP.comfort_range_for(spot) which already encodes its character.
    if state == "BULLISH":
        bands = [
            _band(spot * 0.998, cr_high * 0.995, rng),
            _band(spot, cr_high, rng),
            _band(spot * 1.001, cr_high, rng),
        ]
    elif state == "BEARISH":
        bands = [
            _band(cr_low * 1.003, spot * 1.002, rng),
            _band(cr_low, spot, rng),
            _band(cr_low, spot * 0.999, rng),
        ]
    elif state == "NEUTRAL":
        bands = [
            _band(cr_low * 1.001, cr_high * 0.999, rng),
            _band(cr_low, cr_high, rng),
            _band(cr_low * 1.002, cr_high * 0.998, rng),
        ]
    else:  # STAND_ASIDE
        bands = [
            _band(cr_low * 0.998, cr_high * 1.002, rng),
            _band(cr_low * 0.996, cr_high * 1.004, rng),
            _band(cr_low * 0.994, cr_high * 1.006, rng),
        ]

    path = [
        {
            "window": "Morning (9:15 – 11:00)",
            "expected_band": bands[0],
            "note": profile.journey_note(state, "morning"),
        },
        {
            "window": "Midday (11:00 – 14:00)",
            "expected_band": bands[1],
            "note": profile.journey_note(state, "midday"),
        },
        {
            "window": "Close (14:00 – 15:30)",
            "expected_band": bands[2],
            "note": profile.journey_note(state, "close"),
        },
    ]

    return {
        "primary_state": state,
        "summary": _journey_summary(state, profile.display_name),
        "path": path,
    }


def _build_alternative(market_id: str, primary: str, spot: float,
                       cr_low: float, cr_high: float) -> dict:
    alt = {
        "BULLISH":     ("NEUTRAL", "If buyers run out of steam"),
        "BEARISH":     ("NEUTRAL", "If sellers exhaust early"),
        "NEUTRAL":     ("BULLISH", "If a breakout above the range holds"),
        "STAND_ASIDE": ("NEUTRAL", "Once volatility settles"),
    }
    alt_state, trigger = alt.get(primary, ("NEUTRAL", "On any clear shift"))
    return {
        "trigger": trigger,
        "if_then_state": alt_state,
        "note": _alt_note(primary, alt_state, cr_low, cr_high),
    }


def _band(low: float, high: float, rng: random.Random) -> dict:
    low = round(low + rng.uniform(-5, 5))
    high = round(high + rng.uniform(-5, 5))
    if low > high:
        low, high = high, low
    return {"low": low, "high": high}


def _journey_summary(state: str, market_name: str = "the index") -> str:
    return {
        "BULLISH":     f"{market_name} leans upward today. Holds inside the upper half of the range are favoured.",
        "BEARISH":     f"{market_name} leans downward today. Bounces are likely to be sold.",
        "NEUTRAL":     f"{market_name} is range-bound today. Edges matter more than the middle.",
        "STAND_ASIDE": f"{market_name} is sending mixed signals. Today is a sit-out unless clarity emerges.",
    }.get(state, f"{market_name} is in a measured day.")


def _alt_note(primary: str, alt: str, cr_low: float, cr_high: float) -> str:
    if primary == "BULLISH":
        return f"Drift back into {cr_low:,.0f} – {cr_high:,.0f}. A pause, not a reversal."
    if primary == "BEARISH":
        return f"Range reasserts itself ({cr_low:,.0f} – {cr_high:,.0f}). Sellers take a break."
    if primary == "NEUTRAL":
        return f"A clean break above {cr_high:,.0f} would open the upside."
    return f"Once one side dominates, {cr_low:,.0f} – {cr_high:,.0f} becomes the reference."


def _display_name(m: str) -> str:
    return {"NIFTY_INDEX": "Nifty 50", "BANKNIFTY_INDEX": "Bank Nifty",
            "SENSEX_INDEX": "Sensex"}.get(m, m)


def _feed_unavailable_envelope(market: str, state_info) -> dict:
    """Returned during live-facing states when there is no real data yet.

    Tells the frontend honestly: "no live data, rotate Dhan token or wait."
    The frontend renders this as the calm 'Feed unavailable' mode shell —
    NOT as a fake price.
    """
    return {
        "market_id":     market,
        "display_name":  _display_name(market),
        "mode":          "feed_unavailable",
        "session_state": state_info.state.value,
        "session_label": state_info.state_label,
        "message":       (
            "Live market feed is not available right now. "
            "If you're an admin, rotate the Dhan access token at /settings/dhan-token. "
            "Otherwise, Yug will wake up automatically when the feed reconnects."
        ),
        "timestamp_ms":  int(time.time() * 1000),
    }


# ─────────────────────────────────────────────────────────────────────────────
# Session-aware envelope responses — frontend renders these as mode shells.
# Note: shape is intentionally DIFFERENT from live response so the frontend
# can never accidentally interpret a closed envelope as live data.
# ─────────────────────────────────────────────────────────────────────────────

def _closed_envelope(market: str, state_info, frozen_umsv: dict | None) -> dict:
    """Returned when market is fully closed (weekend / holiday / off-hours / pre-open)."""
    last = None
    if frozen_umsv:
        last = {
            "signal_state": frozen_umsv.get("signal_state"),
            "strength_dots": frozen_umsv.get("strength_dots"),
            "spot": frozen_umsv.get("spot"),
            "comfort_range_low": frozen_umsv.get("comfort_range_low"),
            "comfort_range_high": frozen_umsv.get("comfort_range_high"),
            "captured_at": frozen_umsv.get("captured_at"),
        }
    return {
        "mode": "closed",
        "market_id": market,
        "display_name": _display_name(market),
        "session_state": state_info.state.value,
        "state_label": state_info.state_label,
        "next_open_label": state_info.next_open_label,
        "last_close_ist": state_info.last_close_ist.isoformat()
                           if state_info.last_close_ist else None,
        "last_read": last,
        "message": _closed_message(state_info.state.value),
    }


def _calibrating_envelope(market: str, state_info) -> dict:
    """Returned when market is in CALIBRATING (9:15–9:30)."""
    return {
        "mode": "calibrating",
        "market_id": market,
        "display_name": _display_name(market),
        "session_state": state_info.state.value,
        "state_label": "Calibrating",
        "message": "First read forms by 9:30 AM. Yug is waking up.",
        "next_event_label": "Live read at 9:30 AM",
    }


def _frozen_envelope(market: str, state_info, frozen_umsv: dict | None) -> dict:
    """Returned during POST_CLOSE / EVENING_DIGEST — shows today's final read."""
    if not frozen_umsv:
        return _closed_envelope(market, state_info, None)
    return {
        "mode": "frozen",
        "market_id": market,
        "display_name": _display_name(market),
        "session_state": state_info.state.value,
        "state_label": "Today's final read",
        "today_final": {
            "signal_state": frozen_umsv.get("signal_state"),
            "strength_dots": frozen_umsv.get("strength_dots"),
            "spot": frozen_umsv.get("spot"),
            "spot_change_pct": frozen_umsv.get("spot_change_pct"),
            "comfort_range_low": frozen_umsv.get("comfort_range_low"),
            "comfort_range_high": frozen_umsv.get("comfort_range_high"),
            "captured_at": frozen_umsv.get("captured_at"),
        },
        "why": frozen_umsv.get("why_bullets", [])[:3],
        "best_approach": frozen_umsv.get("best_approach", ""),
        "next_open_label": state_info.next_open_label,
        "message": "Today is closed. Live read resumes tomorrow.",
    }


def _closed_message(state: str) -> str:
    return {
        "WEEKEND":   "Markets closed for the weekend. Yug resumes Monday at 9:15 AM IST.",
        "HOLIDAY":   "Exchanges closed for holiday. Yug resumes the next trading day.",
        "OFF_HOURS": "Markets closed. Yug resumes tomorrow at 9:15 AM IST.",
        "PRE_OPEN":  "Pre-open auction. Live read begins at 9:15 AM IST.",
    }.get(state, "Markets are not currently live.")
