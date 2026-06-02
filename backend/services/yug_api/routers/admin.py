"""Admin routes — beta allowlist management, ops.

All endpoints require a valid Bearer JWT with the 'admin:write' scope.
The first admin token is minted manually via scripts/ops/mint_admin_token.py.
"""
from __future__ import annotations

import logging

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, EmailStr

from ..admin_identity import is_admin_email
from ..analytics import daily_counts, total_counts
from ..auth.beta_allowlist import (
    add_to_allowlist,
    allowlist_count,
    list_allowlist,
    remove_from_allowlist,
)
from ..auth.dependencies import get_current_user, require_scope
from ..auth.jwt import JWTClaims

log = logging.getLogger(__name__)
router = APIRouter(prefix="/admin", tags=["admin"])

_require_admin = require_scope("admin:write")


async def _require_admin_email_or_scope(
    claims: JWTClaims = Depends(get_current_user),
) -> JWTClaims:
    """Accept the admin email OR the admin:write scope.

    The configured ADMIN_EMAIL bypasses scope checks so the founder can use
    rotation immediately after sign-up without re-minting a scoped JWT.
    """
    if is_admin_email(claims.email):
        return claims
    if "admin:write" in claims.scope:
        return claims
    raise HTTPException(status_code=403, detail="admin only")


class InviteBody(BaseModel):
    email: EmailStr


class InviteListBody(BaseModel):
    emails: list[EmailStr]


class RotateDhanTokenBody(BaseModel):
    token: str


# ── Beta allowlist ────────────────────────────────────────────────────────────

@router.get("/beta/invitees", summary="List all beta invitees")
async def list_invitees(
    request: Request,
    claims: JWTClaims = Depends(_require_admin),
):
    redis = request.app.state.redis
    emails = await list_allowlist(redis)
    count = await allowlist_count(redis)
    return {"count": count, "emails": emails}


@router.post("/beta/invite", status_code=201, summary="Add single beta invitee")
async def invite_user(
    body: InviteBody,
    request: Request,
    claims: JWTClaims = Depends(_require_admin),
):
    redis = request.app.state.redis
    await add_to_allowlist(str(body.email), redis)
    log.info("Admin %s invited %s to beta", claims.email, body.email)
    return {"invited": str(body.email)}


@router.post("/beta/invite-batch", status_code=201, summary="Bulk-add beta invitees")
async def invite_users_batch(
    body: InviteListBody,
    request: Request,
    claims: JWTClaims = Depends(_require_admin),
):
    redis = request.app.state.redis
    for email in body.emails:
        await add_to_allowlist(str(email), redis)
    log.info("Admin %s batch-invited %d users to beta", claims.email, len(body.emails))
    return {"invited_count": len(body.emails), "invited": [str(e) for e in body.emails]}


@router.delete("/beta/invite", summary="Remove a beta invitee")
async def revoke_invite(
    body: InviteBody,
    request: Request,
    claims: JWTClaims = Depends(_require_admin),
):
    redis = request.app.state.redis
    await remove_from_allowlist(str(body.email), redis)
    log.info("Admin %s removed %s from beta allowlist", claims.email, body.email)
    return {"removed": str(body.email)}


# ── Analytics ────────────────────────────────────────────────────────────────

@router.get("/analytics/today", summary="Today's event counts (unique users)")
async def analytics_today(
    request: Request,
    claims: JWTClaims = Depends(_require_admin),
):
    redis = request.app.state.redis
    return {"date": "today", "counts": await daily_counts(redis)}


@router.get("/analytics/totals", summary="All-time event totals")
async def analytics_totals(
    request: Request,
    claims: JWTClaims = Depends(_require_admin),
):
    redis = request.app.state.redis
    return {"counts": await total_counts(redis)}


# ── Health / ops ──────────────────────────────────────────────────────────────

@router.get("/health/deep", summary="Deep health check (Redis, push store)")
async def deep_health(
    request: Request,
    claims: JWTClaims = Depends(_require_admin),
):
    redis = request.app.state.redis
    checks: dict[str, str] = {}

    try:
        await redis.ping()
        checks["redis"] = "ok"
    except Exception as e:
        checks["redis"] = f"error: {e}"

    try:
        from ..push_store import PushStore
        ps = PushStore(redis)
        count = await ps.count()
        checks["push_store"] = f"ok ({count} subscriptions)"
    except Exception as e:
        checks["push_store"] = f"error: {e}"

    all_ok = all(v.startswith("ok") for v in checks.values())
    return {
        "status": "ok" if all_ok else "degraded",
        "checks": checks,
    }


# ── Historian admin (CP3) ────────────────────────────────────────────────────

@router.post("/historian/snapshot-day", summary="Manually trigger DayRecord snapshot")
async def trigger_snapshot_day(
    request: Request,
    claims: JWTClaims = Depends(_require_admin),
):
    """QA / ops hook to force a DayRecord write outside the 15:35 IST cron."""
    from ..historian import get_historian
    historian = get_historian()
    record = await historian.snapshot_day(request.app.state.umsv_store)
    log.info("Admin %s triggered DayRecord snapshot for %s", claims.email, record.trading_day)
    return {
        "trading_day": record.trading_day,
        "markets_snapshotted": list(record.markets.keys()),
        "captured_at_ts": record.captured_at_ts,
    }


@router.post("/historian/snapshot-week", summary="Manually trigger WeekRecord snapshot")
async def trigger_snapshot_week(
    request: Request,
    claims: JWTClaims = Depends(_require_admin),
):
    from ..historian import get_historian
    historian = get_historian()
    record = await historian.snapshot_week()
    log.info("Admin %s triggered WeekRecord snapshot for week %s", claims.email, record.week_start)
    return {
        "week_start": record.week_start,
        "week_end":   record.week_end,
        "markets_in_week": list(record.markets.keys()),
    }


@router.get("/insights/today", summary="Today's locked insights (all markets)")
async def admin_insights_today(
    request: Request,
    claims: JWTClaims = Depends(_require_admin_email_or_scope),
):
    """Diagnostic: what every market is showing on the Understanding screen today."""
    from ..insights import read_all_today
    return await read_all_today(request.app.state.redis)


@router.post("/insights/regenerate", summary="Force re-generation of today's insights")
async def admin_insights_regenerate(
    request: Request,
    claims: JWTClaims = Depends(_require_admin_email_or_scope),
):
    """Force a fresh Gemini batch.  Overwrites the locked cache for today.

    Use sparingly — the anti-fluctuation rule means users see whatever this
    overwrites with for the rest of the day.
    """
    from ..insights import generate_for_today
    umsv_store = request.app.state.umsv_store
    summary = await generate_for_today(request.app.state.redis, umsv_store, force=True)
    log.info("Admin %s force-regenerated insights — %s", claims.email, summary)
    return {"regenerated": True, "summary": summary}


@router.get("/dhan/chain/status", summary="Per-market option chain cache status")
async def dhan_chain_status(
    request: Request,
    claims: JWTClaims = Depends(_require_admin_email_or_scope),
):
    """Diagnostic: how stale is each market's cached chain, and how many strikes?"""
    from ..dhan_chain_cache import cache_age_sec, read_cached_chain
    out: dict[str, dict] = {}
    for market in ("NIFTY_INDEX", "BANKNIFTY_INDEX", "SENSEX_INDEX"):
        age = await cache_age_sec(request.app.state.redis, market)
        chain = await read_cached_chain(request.app.state.redis, market)
        out[market] = {
            "age_sec":      age,
            "strike_count": len(chain) if chain else 0,
            "has_cache":    chain is not None,
        }
    return {"markets": out}


@router.post("/historian/fetch-news", summary="Manually fetch RSS news headlines")
async def trigger_fetch_news(
    request: Request,
    claims: JWTClaims = Depends(_require_admin_email_or_scope),
):
    from ..historian import fetch_all_headlines, store_headlines
    from ..market_session import MarketClock
    today_iso = MarketClock.now_ist().date().isoformat()
    headlines = await fetch_all_headlines()
    await store_headlines(request.app.state.redis, today_iso, headlines)
    log.info("Admin %s fetched %d news headlines for %s",
             claims.email, len(headlines), today_iso)
    return {"fetched_count": len(headlines), "stored_for": today_iso,
            "sample_titles": [h["title"] for h in headlines[:3]]}


@router.post("/historian/fetch-cues", summary="Manually fetch overnight cues")
async def trigger_fetch_cues(
    claims: JWTClaims = Depends(_require_admin),
):
    from datetime import date
    from ..historian import fetch_overnight_cues, get_historian
    cues = await fetch_overnight_cues()
    today_iso = date.today().isoformat()
    historian = get_historian()
    await historian.write_overnight_cues(today_iso, {"cues": cues})
    return {"fetched": cues, "stored_for": today_iso}


@router.get("/historian/day/{day_iso}", summary="Read a stored DayRecord")
async def admin_read_day_record(
    day_iso: str,
    claims: JWTClaims = Depends(_require_admin),
):
    from ..historian import get_historian
    rec = await get_historian().read_full_day_record(day_iso)
    if not rec:
        raise HTTPException(status_code=404, detail=f"No DayRecord for {day_iso}")
    return rec


# ── Dhan token rotation (CP6.5) ──────────────────────────────────────────────

@router.get("/dhan/token/status", summary="Current Dhan token status (no token value)")
async def dhan_token_status(
    request: Request,
    claims: JWTClaims = Depends(_require_admin_email_or_scope),
):
    """Returns time-to-expiry, who rotated it, and whether the env fallback exists.

    Used by the mobile rotation page to show the countdown.  Never returns the
    token value itself.
    """
    from ..dhan_token_store import get_store
    store = get_store()
    if store is None:
        raise HTTPException(status_code=503, detail="token store not configured")
    return await store.get_status()


@router.post("/dhan/token", summary="Rotate the Dhan access token")
async def rotate_dhan_token(
    body: RotateDhanTokenBody,
    request: Request,
    claims: JWTClaims = Depends(_require_admin_email_or_scope),
):
    """Accept a freshly-minted Dhan access token and hot-swap it.

    Steps:
      1. Validate the token (non-empty string).
      2. Write to Redis with a 23 h TTL (one hour shorter than Dhan's 24 h, so
         the system enters FEED_UNAVAILABLE *before* upstream auth fails).
      3. Ask the live feed consumer to reconnect with the new credential.

    The token is never logged.
    """
    from ..dhan_token_store import get_store
    store = get_store()
    if store is None:
        raise HTTPException(status_code=503, detail="token store not configured")

    tok = body.token.strip()
    if not tok:
        raise HTTPException(status_code=400, detail="token must not be empty")
    if len(tok) < 20:
        # Dhan tokens are JWTs — sanity check
        raise HTTPException(status_code=400, detail="token looks too short to be a Dhan JWT")

    try:
        await store.set_token(tok, set_by=claims.email or claims.sub or "admin")
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    consumer = getattr(request.app.state, "feed_consumer", None)
    reconnect_triggered = False
    if consumer is not None:
        try:
            await consumer.request_reconnect()
            reconnect_triggered = True
        except Exception:
            log.exception("dhan token rotation: consumer reconnect failed")

    # Out-of-band immediate chain fetch — don't make the user wait for the
    # next 60-second tick of the refresh loop.  Fire-and-forget so the rotate
    # endpoint still returns instantly.
    import asyncio as _asyncio
    from ..dhan_chain_cache import refresh_now
    chain_refresh_kicked = False
    try:
        _asyncio.create_task(refresh_now(request.app.state.redis))
        chain_refresh_kicked = True
    except Exception:
        log.exception("dhan token rotation: immediate chain refresh kick failed")

    log.info("Admin %s rotated Dhan token (reconnect=%s, chain_refresh=%s)",
             claims.email, reconnect_triggered, chain_refresh_kicked)
    status_after = await store.get_status()
    return {
        "rotated": True,
        "reconnect_triggered": reconnect_triggered,
        "chain_refresh_kicked": chain_refresh_kicked,
        "status": status_after,
    }


# ── Audit (CP5) ──────────────────────────────────────────────────────────────

# IMPORTANT: more-specific route FIRST so /recent isn't swallowed by /{day_iso}.

@router.get("/audit/signals/{market}/recent",
            summary="Most-recent signal transitions for a market (today)")
async def admin_read_signal_audit_recent(
    market: str,
    limit: int = 50,
    claims: JWTClaims = Depends(_require_admin),
):
    from ..audit import get_audit
    valid_markets = {"NIFTY_INDEX", "BANKNIFTY_INDEX", "SENSEX_INDEX"}
    if market not in valid_markets:
        raise HTTPException(status_code=400, detail=f"Unknown market: {market}")

    entries = await get_audit().get_recent(market, limit=limit)
    return {"market": market, "transitions": entries, "count": len(entries)}


@router.get("/audit/signals/{market}/{day_iso}",
            summary="Read all signal transitions for a market on a given day")
async def admin_read_signal_audit(
    market: str,
    day_iso: str,
    claims: JWTClaims = Depends(_require_admin),
):
    """Chronological list of every stable-signal transition.

    Used to answer user questions like
      "Why did Yug flip from Bullish to Bearish at 11:14?"
    in 30 seconds.
    """
    from ..audit import get_audit
    valid_markets = {"NIFTY_INDEX", "BANKNIFTY_INDEX", "SENSEX_INDEX"}
    if market not in valid_markets:
        raise HTTPException(status_code=400, detail=f"Unknown market: {market}")

    entries = await get_audit().get_for(market, day_iso)
    return {
        "market": market,
        "trading_day": day_iso,
        "transitions": entries,
        "count": len(entries),
    }
