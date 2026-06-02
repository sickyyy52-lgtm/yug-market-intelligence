"""Yug API Gateway — FastAPI

Single trusted boundary between the public web and the Igrix backend.
Provides REST endpoints + WebSocket real-time push for the Yug PWA.

Auth:   RS256 JWT (15 min access / 30 day refresh rotation)
WS:     /ws/signal?token=<jwt>  →  subscription protocol
Rate:   Redis sliding window, per-tier (beta/free/pro/institutional)
Push:   Web Push (VAPID) — signal state changes + daily brief at 08:30 IST
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import time
from contextlib import asynccontextmanager

import redis.asyncio as aioredis
from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.cron import CronTrigger
from fastapi import FastAPI, Query, WebSocket, WebSocketDisconnect, status
from fastapi.middleware.cors import CORSMiddleware
from jose import JWTError
from prometheus_fastapi_instrumentator import Instrumentator

from .audit import configure_audit
from .auth.jwt import get_public_key_pem, verify_access_token
from .dev_seeder import is_enabled as dev_seeder_enabled, seed_loop as dev_seed_loop
from .dhan_chain_cache import refresh_loop as dhan_chain_refresh_loop
from .dhan_token_store import configure as configure_dhan_token_store, get_store as get_dhan_token_store
from .feed_consumer import DhanFeedConsumer, is_live_feed_enabled
from .feed_health import configure as configure_feed_health
from .greeks import (
    configure_iv_history as _configure_iv_history,
    configure_oi_tracker as _configure_oi_tracker,
    compute_greeks_snapshot,
    get_iv_history,
)
from .historian import (
    configure as configure_historian,
    fetch_overnight_cues,
    get_historian,
)
from .market_session import MarketClock, SessionState
from .signal_stability import apply_stability, configure as configure_stability
from .integrations.sentry import init_sentry
from .middleware.rate_limit import get_ws_limit
from .middleware.security_headers import SecurityHeadersMiddleware
from .push_sender import (
    broadcast_push, daily_brief_payload, dhan_token_reminder_payload,
    signal_change_payload,
)
from .push_store import PushStore
from .routers import admin, auth, brief, clarity, market, plans, push, signal, understanding, user
from .umsv_store import UMSVStore
from .websocket_manager import WebSocketManager

logging.basicConfig(level=os.getenv("LOG_LEVEL", "INFO"))
logger = logging.getLogger(__name__)

_ENV = os.getenv("ENVIRONMENT", "development")

# Initialise Sentry before anything else that might throw
init_sentry()

ws_manager = WebSocketManager()
umsv_store: UMSVStore | None = None

_LIVE_MARKETS = ["NIFTY_INDEX", "BANKNIFTY_INDEX", "SENSEX_INDEX"]
_ENGINE_CYCLE_S = 2.0

# In-process cache of last known signal state per market (avoids Redis round-trip
# for state-change detection on every engine cycle).
_last_signal_state: dict[str, str] = {}


async def _engine_loop(redis_client: aioredis.Redis, push_store: PushStore) -> None:
    """Background task: ChainBuffer → IgrixPipeline → Redis + WS broadcast + push."""
    from services.igrix_engines.pipeline import get_pipeline
    from services.igrix_ingestor.chain_buffer import get_buffer

    store = UMSVStore(redis_client)

    while True:
        for market_id in _LIVE_MARKETS:
            buf = get_buffer(market_id)
            if not buf.has_data():
                continue
            try:
                chain = buf.snapshot()
                if chain is None:
                    continue
                pipeline = get_pipeline(market_id)
                raw_umsv = await asyncio.to_thread(pipeline.run, chain)

                # ── Apply Signal Stability Layer ─────────────────────────
                # Raw engine output may flip rapidly.  Stabilize first so
                # the UI only ever sees confirmed transitions.
                umsv = await apply_stability(market_id, raw_umsv)

                # store.set() is gated by MarketClock — silently skips when
                # the market isn't writable.  Broadcast only on successful write.
                if await store.set(market_id, umsv):
                    await ws_manager.broadcast(market_id, umsv)

                # ── Signal state change → push notification ───────────────
                new_state = umsv.get("signal_state")
                old_state = _last_signal_state.get(market_id)
                if new_state and old_state and old_state != new_state:
                    logger.info(
                        "Signal state change: %s %s → %s — sending push",
                        market_id, old_state, new_state,
                    )
                    await _push_signal_change(push_store, market_id, old_state, new_state)
                if new_state:
                    _last_signal_state[market_id] = new_state

                logger.debug("Engine cycle: %s state=%s", market_id, new_state)
            except Exception:
                logger.exception("Engine loop error for %s", market_id)

        await asyncio.sleep(_ENGINE_CYCLE_S)


async def _push_signal_change(
    push_store: PushStore,
    market_id: str,
    old_state: str,
    new_state: str,
) -> None:
    """Broadcast a signal-change push to all subscribed users."""
    try:
        subs = await push_store.get_all_subscriptions()
        if not subs:
            return
        payload = signal_change_payload(market_id, old_state, new_state)
        await broadcast_push(subs, payload)
    except Exception:
        logger.exception("push: signal change broadcast failed")


async def _push_daily_brief(push_store: PushStore) -> None:
    """Send Daily Brief push at 08:30 IST — called by APScheduler."""
    logger.info("push: sending daily brief notifications")
    try:
        subs = await push_store.get_all_subscriptions()
        if not subs:
            logger.info("push: no subscribers for daily brief")
            return
        payload = daily_brief_payload()
        sent, failed = await broadcast_push(subs, payload)
        logger.info("push: daily brief sent=%d failed=%d", sent, failed)
    except Exception:
        logger.exception("push: daily brief broadcast failed")


@asynccontextmanager
async def lifespan(app: FastAPI):
    global umsv_store
    redis_url = os.getenv("REDIS_URL", "redis://localhost:6379")
    redis = aioredis.from_url(redis_url, decode_responses=True)
    try:
        await redis.ping()
    except Exception as exc:
        if _ENV != "development":
            raise
        logger.warning(
            "redis: could not connect to %s (%s); falling back to in-memory fakeredis for local development",
            redis_url,
            exc,
        )
        from fakeredis.aioredis import FakeRedis

        redis = FakeRedis(decode_responses=True)
    umsv_store = UMSVStore(redis)
    push_store = PushStore(redis)

    app.state.redis = redis
    app.state.umsv_store = umsv_store
    app.state.ws_manager = ws_manager
    app.state.push_store = push_store

    # Wire the Signal Stability Layer to Redis so its state survives restarts
    configure_stability(redis)
    configure_historian(redis)        # CP3: Historian uses the same Redis
    _configure_iv_history(redis)      # CP4: IV history tracker
    _configure_oi_tracker(redis)      # CP4: OI concentration tracker
    configure_audit(redis)            # CP5: signal transition audit log
    configure_feed_health(redis)      # CP5: upstream feed health monitor
    configure_dhan_token_store(redis) # CP6.5: hot-swappable Dhan access token

    # ── Admin user seeding (idempotent) ──────────────────────────────────────
    # Ensures the configured ADMIN_EMAIL can log in immediately after first
    # boot using ADMIN_DEFAULT_PASSWORD. Safe to call on every boot — existing
    # admin records are reconciled back to the configured source of truth.
    try:
        from .admin_identity import admin_email, admin_default_password
        from .user_store import ensure_admin_account
        _admin_email = admin_email()
        await ensure_admin_account(
            email=_admin_email,
            password=admin_default_password(),
            redis=redis,
        )
        logger.info("admin: ensured admin user %s", _admin_email)
    except Exception:
        logger.exception("admin: seed failed (non-fatal)")
    logger.info("market_session: stability + historian + greeks + audit + feed_health configured")
    logger.info("market_session: current state = %s", MarketClock.current_state().value)

    engine_task = asyncio.create_task(_engine_loop(redis, push_store))
    logger.info("Yug API started — engine pipeline running")

    # ── Dhan option-chain cache refresh loop ──────────────────────────────
    # Pulls live chain every 5 min during writable session; populates Redis
    # so the Understanding endpoint can render real Greeks instead of synth.
    chain_refresh_task = asyncio.create_task(dhan_chain_refresh_loop(redis))

    # ── Live Dhan WebSocket feed (CP6) ───────────────────────────────────────
    # Started only when DHAN_CLIENT_ID is present (production / staging with real creds).
    # In local dev without credentials the dev_seeder below handles synthetic data.
    feed_consumer_task: asyncio.Task | None = None
    if is_live_feed_enabled():
        consumer = DhanFeedConsumer()
        feed_consumer_task = asyncio.create_task(consumer.run())
        app.state.feed_consumer = consumer
        logger.info("dhan_feed: consumer started — routing live ticks to ChainBuffer")
    else:
        logger.info("dhan_feed: DHAN_CLIENT_ID not set — live feed disabled (dev mode)")

    # ── Dev UMSV seeder ──────────────────────────────────────────────────────
    # In local dev (no live Dhan feed), populate the UMSV store with realistic
    # stub data so all 4 screens have something to render.  Production never
    # runs this — guarded on ENVIRONMENT=development.
    dev_seed_task: asyncio.Task | None = None
    if dev_seeder_enabled():
        dev_seed_task = asyncio.create_task(dev_seed_loop(umsv_store, ws_manager))
        logger.info("dev_seeder: enabled (refreshes every 60s) — local dev only")

    # ── Daily Brief scheduler ─────────────────────────────────────────────
    # 08:30 IST = 03:00 UTC (IST is UTC+5:30)
    scheduler = AsyncIOScheduler(timezone="UTC")
    scheduler.add_job(
        _push_daily_brief,
        CronTrigger(hour=3, minute=0, timezone="UTC"),
        args=[push_store],
        id="daily_brief_push",
        replace_existing=True,
    )

    # ── 08:00 IST Dhan token rotation reminder (CP6.5) ────────────────────
    # 08:00 IST = 02:30 UTC. Sends a push to admin subscribers when the token
    # has < 8 h remaining. Founder rotates before 09:15 IST market open.
    async def _remind_dhan_token_rotation() -> None:
        if not is_live_feed_enabled():
            return
        store = get_dhan_token_store()
        if store is None:
            return
        try:
            status_info = await store.get_status()
            ttl = int(status_info.get("ttl_remaining_sec") or 0)
            if ttl > 8 * 3600:
                return  # plenty of headroom — skip
            hours = max(0, ttl // 3600)
            subs = await push_store.get_all_subscriptions()
            if not subs:
                return
            await broadcast_push(subs, dhan_token_reminder_payload(hours))
            logger.info("push: dhan token reminder sent (ttl=%ds)", ttl)
        except Exception:
            logger.exception("push: dhan token reminder failed")

    scheduler.add_job(
        _remind_dhan_token_rotation,
        CronTrigger(day_of_week="mon-fri", hour=2, minute=30, timezone="UTC"),
        id="dhan_token_reminder",
        replace_existing=True,
    )

    # ── 15:30 IST close-of-session freeze hook ────────────────────────────
    # When the live session ends, extend the TTL on the stored signal so it
    # survives the weekend.  The displayed state stays exactly where it ended.
    # 15:30 IST = 10:00 UTC, Mon–Fri.
    async def _freeze_all_markets() -> None:
        if not umsv_store:
            return
        for market in ("NIFTY_INDEX", "BANKNIFTY_INDEX", "SENSEX_INDEX"):
            await umsv_store.freeze_current(market)
        logger.info("market_session: 15:30 IST — frozen all market signals for weekend safety")

    scheduler.add_job(
        _freeze_all_markets,
        CronTrigger(day_of_week="mon-fri", hour=10, minute=0, timezone="UTC"),
        id="close_freeze_hook",
        replace_existing=True,
    )

    # ── 15:35 IST DayRecord snapshot ──────────────────────────────────────
    # 5 minutes after close — the Historian captures the day's record.
    # 15:35 IST = 10:05 UTC.
    async def _snapshot_day() -> None:
        if not umsv_store:
            return
        try:
            historian = get_historian()
            record = await historian.snapshot_day(umsv_store)
            logger.info("historian: snapshot_day captured for %s (%d markets)",
                        record.trading_day, len(record.markets))
        except Exception:
            logger.exception("historian: snapshot_day failed")

    scheduler.add_job(
        _snapshot_day,
        CronTrigger(day_of_week="mon-fri", hour=10, minute=5, timezone="UTC"),
        id="historian_snapshot_day",
        replace_existing=True,
    )

    # ── 15:36 IST Friday WeekRecord snapshot (Friday only) ────────────────
    async def _snapshot_week() -> None:
        try:
            historian = get_historian()
            record = await historian.snapshot_week()
            logger.info("historian: snapshot_week captured for %s",
                        record.week_start)
        except Exception:
            logger.exception("historian: snapshot_week failed")

    scheduler.add_job(
        _snapshot_week,
        CronTrigger(day_of_week="fri", hour=10, minute=6, timezone="UTC"),
        id="historian_snapshot_week",
        replace_existing=True,
    )

    # ── Overnight cues fetch (23:00 IST and 07:30 IST) ────────────────────
    # 23:00 IST = 17:30 UTC, 07:30 IST = 02:00 UTC
    async def _fetch_cues_for_today() -> None:
        try:
            from datetime import date
            historian = get_historian()
            cues = await fetch_overnight_cues()
            today_iso = date.today().isoformat()
            await historian.write_overnight_cues(today_iso, {"cues": cues})
            ok_count = sum(1 for c in cues if c["value"] != "unavailable")
            logger.info("historian: overnight cues fetched (%d/%d ok)",
                        ok_count, len(cues))
        except Exception:
            logger.exception("historian: overnight cues fetch failed")

    scheduler.add_job(
        _fetch_cues_for_today,
        CronTrigger(hour=17, minute=30, timezone="UTC"),  # 23:00 IST
        id="historian_cues_evening",
        replace_existing=True,
    )

    # ── RSS news headlines (07:00 IST + 12:30 IST) ────────────────────────
    # 07:00 IST = 01:30 UTC, 12:30 IST = 07:00 UTC.  Uses the MarketClock IST
    # date so the stored key always matches today (not server-local date).
    async def _fetch_news_for_today() -> None:
        try:
            from .historian import fetch_all_headlines, store_headlines
            today_iso = MarketClock.now_ist().date().isoformat()
            headlines = await fetch_all_headlines()
            await store_headlines(redis, today_iso, headlines)
            logger.info("news_rss: stored %d headlines for %s",
                        len(headlines), today_iso)
        except Exception:
            logger.exception("news_rss: fetch failed")

    scheduler.add_job(
        _fetch_news_for_today,
        CronTrigger(hour=1, minute=30, timezone="UTC"),   # 07:00 IST
        id="news_fetch_morning",
        replace_existing=True,
    )
    scheduler.add_job(
        _fetch_news_for_today,
        CronTrigger(hour=7, minute=0, timezone="UTC"),    # 12:30 IST
        id="news_fetch_midday",
        replace_existing=True,
    )

    # First-run primer: fetch news once at boot so the brief isn't empty until
    # the next cron tick.  Fire-and-forget.
    asyncio.create_task(_fetch_news_for_today())
    scheduler.add_job(
        _fetch_cues_for_today,
        CronTrigger(hour=2, minute=0, timezone="UTC"),    # 07:30 IST
        id="historian_cues_morning",
        replace_existing=True,
    )

    # Boot warmup: fetch cues once at boot if today's missing.  Keeps Daily
    # Brief from looking empty on first deploy / Render restart / local dev.
    async def _warm_cues_if_missing() -> None:
        try:
            from datetime import date
            historian = get_historian()
            today_iso = date.today().isoformat()
            existing = await historian.read_overnight_cues(today_iso)
            if existing and (existing.get("cues") or []):
                return  # already have today's cues — skip
            await _fetch_cues_for_today()
        except Exception:
            logger.exception("historian: cues warm-up failed")

    asyncio.create_task(_warm_cues_if_missing())

    # ── 15:40 IST EOD IV sample (CP4) ─────────────────────────────────────
    # After the freeze + DayRecord snapshot, sample today's IV per market and
    # append it to the 30-day history.  Powers the IV Rank glossary entry.
    async def _sample_eod_iv() -> None:
        if not umsv_store:
            return
        try:
            iv_hist = get_iv_history()
            for market in ("NIFTY_INDEX", "BANKNIFTY_INDEX", "SENSEX_INDEX"):
                umsv = await umsv_store.get(market) or {}
                spot = float(umsv.get("spot", 0) or 0)
                if spot <= 0:
                    continue
                snap = compute_greeks_snapshot(market, spot)
                await iv_hist.append_sample(market, snap.iv_used_pct)
            logger.info("greeks: EOD IV samples appended")
        except Exception:
            logger.exception("greeks: EOD IV sampling failed")

    scheduler.add_job(
        _sample_eod_iv,
        CronTrigger(day_of_week="mon-fri", hour=10, minute=10, timezone="UTC"),  # 15:40 IST
        id="greeks_eod_iv_sample",
        replace_existing=True,
    )

    # ── 15:45 IST daily insight generation (Gemini, locked for 24 h) ─────
    # Runs AFTER the EOD IV sample so the generator sees today's final
    # snapshot.  9 Gemini calls total per day, cached in Redis, served to
    # every user identically.
    async def _generate_daily_insights() -> None:
        if not umsv_store:
            return
        try:
            from .insights import generate_for_today
            summary = await generate_for_today(redis, umsv_store)
            logger.info("insights: daily batch complete — %s", summary)
        except Exception:
            logger.exception("insights: daily generation failed")

    scheduler.add_job(
        _generate_daily_insights,
        CronTrigger(day_of_week="mon-fri", hour=10, minute=15, timezone="UTC"),  # 15:45 IST
        id="insights_daily_generate",
        replace_existing=True,
    )

    # Boot warm-up: if today's insights are missing (cold start / first
    # deploy / weekend boot), generate once so the screen is never empty.
    async def _warm_insights_if_missing() -> None:
        try:
            from .insights import read_all_today, generate_for_today
            current = await read_all_today(redis)
            if all(v is None for v in current.values()):
                logger.info("insights: warm-up — no insights today, generating now")
                await generate_for_today(redis, umsv_store)
        except Exception:
            logger.exception("insights: warm-up failed")

    asyncio.create_task(_warm_insights_if_missing())

    scheduler.start()
    logger.info("push: daily brief scheduler started (fires 03:00 UTC / 08:30 IST)")
    logger.info("market_session: close-freeze hook scheduled (fires 10:00 UTC / 15:30 IST)")

    yield

    scheduler.shutdown(wait=False)
    engine_task.cancel()
    chain_refresh_task.cancel()
    if feed_consumer_task is not None:
        feed_consumer_task.cancel()
    if dev_seed_task is not None:
        dev_seed_task.cancel()
    for task in (engine_task, chain_refresh_task):
        try:
            await task
        except asyncio.CancelledError:
            pass
    if feed_consumer_task is not None:
        try:
            await feed_consumer_task
        except asyncio.CancelledError:
            pass
    if dev_seed_task is not None:
        try:
            await dev_seed_task
        except asyncio.CancelledError:
            pass
    await redis.aclose()
    logger.info("Yug API shutdown")


_is_prod = _ENV == "production"
app = FastAPI(
    title="Yug API",
    version="1.0.0",
    description="Decision-first market clarity API powered by Igrix v3.1",
    lifespan=lifespan,
    docs_url=None if _is_prod else "/docs",
    redoc_url=None if _is_prod else "/redoc",
    openapi_url=None if _is_prod else "/openapi.json",
)

# ── Security headers ──────────────────────────────────────────────────────────
app.add_middleware(SecurityHeadersMiddleware)

# ── CORS ─────────────────────────────────────────────────────────────────────
_origins = os.getenv("CORS_ORIGINS", "http://localhost:5173,http://localhost:3000").split(",")
app.add_middleware(
    CORSMiddleware,
    allow_origins=[o.strip() for o in _origins],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# ── Prometheus ────────────────────────────────────────────────────────────────
Instrumentator().instrument(app).expose(app)

# ── Routers ───────────────────────────────────────────────────────────────────
_V1 = "/api/v1"
app.include_router(auth.router,          prefix=_V1)
app.include_router(signal.router,        prefix=_V1)
app.include_router(user.router,          prefix=_V1)
app.include_router(brief.router,         prefix=_V1)
app.include_router(clarity.router,       prefix=_V1)    # legacy — kept for compat
app.include_router(plans.router,         prefix=_V1)
app.include_router(understanding.router, prefix=_V1)
app.include_router(push.router,          prefix=_V1)
app.include_router(admin.router,         prefix=_V1)
app.include_router(market.router,        prefix=_V1)   # CP1: market session clock


# ── WebSocket — /ws/signal ────────────────────────────────────────────────────
@app.websocket("/ws/signal")
async def signal_websocket(
    websocket: WebSocket,
    token: str = Query(..., description="JWT access token"),
):
    """Real-time UMSV push. Authenticate with ?token=<access_token>.

    After connection, send:
      {"action": "subscribe", "markets": ["NIFTY_INDEX"]}
    """
    try:
        claims = verify_access_token(token)
    except JWTError:
        await websocket.close(code=status.WS_1008_POLICY_VIOLATION, reason="Invalid token")
        return

    ws_limit = get_ws_limit(claims.tier)
    if ws_manager.connection_count(claims.sub) >= ws_limit:
        await websocket.close(
            code=status.WS_1008_POLICY_VIOLATION,
            reason=f"WS connection limit ({ws_limit}) reached for {claims.tier} tier",
        )
        return

    session = await ws_manager.connect(websocket, claims.sub, claims.tier)
    await ws_manager.handle(session, app.state.umsv_store)


# ── Legacy WebSocket ──────────────────────────────────────────────────────────
@app.websocket("/ws/umsv")
async def umsv_websocket_legacy(websocket: WebSocket, market: str = "NIFTY_INDEX"):
    """Legacy WS endpoint — no auth. Use /ws/signal for new clients."""
    await websocket.accept()
    try:
        while True:
            data = await app.state.umsv_store.get(market)
            if data:
                await websocket.send_text(json.dumps({
                    "type": "umsv_update",
                    "market": market,
                    "timestamp_ms": int(time.time() * 1000),
                    "data": data,
                }))
            await asyncio.sleep(2)
    except WebSocketDisconnect:
        pass


# ── Health + meta ─────────────────────────────────────────────────────────────
@app.get("/health", tags=["meta"])
async def health():
    return {"status": "ok", "service": "yug-api", "version": "1.0.0"}


@app.get("/auth/public-key", tags=["auth"])
async def get_public_key():
    """Return the RS256 public key PEM for client-side JWT verification."""
    return {"algorithm": "RS256", "public_key_pem": get_public_key_pem()}


@app.get("/", tags=["meta"])
async def root():
    return {"message": "Yug API v1.0 — Decision-first market clarity", "docs": "/docs"}
