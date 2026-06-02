"""GET /api/v1/brief — Daily Brief.

CP3: Now reads from the Historian.  Yesterday's data is real — captured at
15:35 IST every trading day.  Weekends serve a WeekRecord-driven recap.

Behaviour by session state:
  · Weekday morning  → weekday brief (yesterday + today's prep)
  · Weekend          → weekend brief (week recap)
  · During live      → still serves weekday brief (yesterday is fixed)
  · No DayRecord yet → "first run" message (honest)
"""
from __future__ import annotations

import logging
import time
from datetime import datetime
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, Request

from ..auth.dependencies import JWTClaims, get_current_user
from ..historian import (
    compose_daily_brief, compose_weekend_brief, get_historian,
    read_headlines,
)
from ..market_session import MarketClock, SessionState
from ..user_store import get_user_by_id

router = APIRouter(tags=["brief"])
IST = ZoneInfo("Asia/Kolkata")
log = logging.getLogger(__name__)


def _today_date_label(now: datetime) -> str:
    return f"{now.strftime('%A')}, {now.day} {now.strftime('%B')}"


@router.get("/brief")
async def get_daily_brief(request: Request, _claims: JWTClaims = Depends(get_current_user)):
    # Use MarketClock so MARKET_CLOCK_NOW (test overrides) and prod IST agree.
    now_ist = MarketClock.now_ist()
    state_info = MarketClock.state_info()
    session_state = state_info.state
    user = await get_user_by_id(_claims.sub, request.app.state.redis)
    greeting = _greeting(now_ist, user.full_name if user else "")

    today_iso = now_ist.date().isoformat()
    try:
        historian = get_historian()
    except RuntimeError:
        # Historian not configured (defensive — should only hit in legacy tests).
        # Fall through to first-run brief so the endpoint still returns 200.
        from ..historian.composer import _first_run_brief
        return _first_run_brief(
            today_date_label=_today_date_label(now_ist),
            greeting=greeting,
            session_label=_session_label(now_ist),
            today_states={},
            overnight_cues=None,
        )

    # ── Weekend / Holiday → WeekRecord-driven brief ───────────────────────
    if session_state in (SessionState.WEEKEND, SessionState.HOLIDAY):
        week_rec_obj = await historian.latest_week_record()
        week_dict = None
        if week_rec_obj:
            # Convert dataclass-style WeekRecord into plain dict for composer
            from dataclasses import asdict
            week_dict = asdict(week_rec_obj)
        return compose_weekend_brief(
            week_record=week_dict,
            today_date_label=_today_date_label(now_ist),
            greeting=greeting,
            next_open_label=state_info.next_open_label,
        )

    # ── Weekday brief — try the pre-rendered version first ────────────────
    prerendered = await historian.read_prerendered_brief(today_iso)
    if prerendered:
        # Refresh greeting + session label to be live (small fields)
        prerendered["greeting"] = greeting
        prerendered["session_label"] = _session_label(now_ist)
        # Always attach the freshest news (not cached inside the brief)
        prerendered["news_headlines"] = await _safe_read_news(request, today_iso) or []
        prerendered["news_date_iso"] = today_iso
        return prerendered

    # ── Otherwise compose on the fly from yesterday's DayRecord ───────────
    yesterday = await historian.yesterday_record()
    cues_entry = await historian.read_overnight_cues(today_iso)
    overnight_cues = (cues_entry or {}).get("cues") if cues_entry else None

    today_state_per_market: dict[str, str] = {}
    try:
        for market in ("NIFTY_INDEX", "BANKNIFTY_INDEX", "SENSEX_INDEX"):
            umsv = await request.app.state.umsv_store.get(market)
            today_state_per_market[market] = (umsv or {}).get("signal_state", "CALIBRATING")
    except Exception:
        log.debug("brief: failed to read today state per market", exc_info=True)

    brief = compose_daily_brief(
        yesterday_record=yesterday,
        today_state_per_market=today_state_per_market,
        overnight_cues=overnight_cues,
        today_date_label=_today_date_label(now_ist),
        greeting=greeting,
        session_label=_session_label(now_ist),
    )

    # ── Global news headlines (fresh on every render, not cached in the brief) ──
    # Read separately so a news refresh during the day shows up immediately.
    brief["news_headlines"] = await _safe_read_news(request, today_iso) or []
    brief["news_date_iso"] = today_iso

    # Cache the heavy parts for the rest of the day (so subsequent reads are instant)
    try:
        cacheable = dict(brief)
        cacheable.pop("news_headlines", None)
        cacheable.pop("news_date_iso", None)
        await historian.write_prerendered_brief(today_iso, cacheable)
    except Exception:
        pass
    return brief


async def _safe_read_news(request, day_iso: str):
    """Read today's stored RSS headlines.  Never raises."""
    try:
        return await read_headlines(request.app.state.redis, day_iso)
    except Exception:
        log.debug("brief: news read failed", exc_info=True)
        return None


# ─────────────────────────────────────────────────────────────────────────────

def _greeting(now: datetime, full_name: str = "") -> str:
    hour = now.hour
    if hour < 12:
        base = "Good Morning"
    elif hour < 17:
        base = "Good Afternoon"
    else:
        base = "Good Evening"

    first_name = _first_name(full_name)
    return f"{base}, {first_name}" if first_name else base


def _first_name(full_name: str) -> str:
    parts = [part for part in (full_name or "").strip().split() if part]
    if not parts:
        return ""
    return parts[0]


def _session_label(now: datetime) -> str:
    hour = now.hour
    if hour < 9 or (hour == 9 and now.minute < 15):
        return "Pre-market"
    if hour < 15 or (hour == 15 and now.minute <= 30):
        return "Market open"
    return "After hours"
