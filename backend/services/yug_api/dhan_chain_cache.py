"""Dhan option-chain cache — pulls live chain from Dhan REST and caches in Redis.

Refresh cadence: every 5 minutes during a writable market session.  Outside
the live session, the last cached chain stays fresh (read-only) until TTL.

Storage:
  Redis key                       Value                          TTL
  ──────────────────────────────────────────────────────────────────
  dhan:chain:{market_id}          {fetched_at_ts, chain[]}        15 min

The Understanding endpoint reads this and passes `option_chain` to
compute_greeks_snapshot(), which yields *real* per-strike Greeks instead of
synthesised values.  When no chain is cached (cold start, token expiry,
weekend), the snapshot transparently falls back to the synthesised path.

The fetcher is fail-soft on every layer:
  · No token       → skip silently
  · REST 401       → log warn, skip cycle
  · Parse error    → keep previous cache
  · Redis down     → keep in-memory
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import time
from datetime import date, datetime, timedelta
from typing import Any

import httpx
import redis.asyncio as aioredis

from . import dhan_token_store
from .market_session import MarketClock

log = logging.getLogger(__name__)

_DHAN_REST_BASE = "https://api.dhan.co/v2"
_HTTP_TIMEOUT = 8.0

_CACHE_TTL_SEC = 10 * 60          # 10 min — covers brief network blips
_REFRESH_INTERVAL_SEC = 60        # 60 sec — fresh enough for derivatives, well under Dhan limits

# Display name → Dhan REST underlying string
_MARKET_TO_UNDERLYING = {
    "NIFTY_INDEX":     "NIFTY",
    "BANKNIFTY_INDEX": "BANKNIFTY",
    "SENSEX_INDEX":    "SENSEX",
}


def _key(market_id: str) -> str:
    return f"dhan:chain:{market_id}"


# ─────────────────────────────────────────────────────────────────────────────
# Public read API — used by Understanding endpoint
# ─────────────────────────────────────────────────────────────────────────────

async def read_cached_chain(
    redis: aioredis.Redis,
    market_id: str,
) -> list[dict[str, Any]] | None:
    """Return cached chain rows for a market, or None if absent/stale.

    Never raises. Safe to call from any request path.
    """
    try:
        raw = await redis.get(_key(market_id))
        if not raw:
            return None
        data = json.loads(raw)
        chain = data.get("chain")
        if not chain:
            return None
        return chain
    except Exception:
        log.debug("dhan_chain_cache: read failed for %s", market_id, exc_info=True)
        return None


async def cache_age_sec(
    redis: aioredis.Redis,
    market_id: str,
) -> int | None:
    """Seconds since last successful chain fetch. None if never fetched."""
    try:
        raw = await redis.get(_key(market_id))
        if not raw:
            return None
        data = json.loads(raw)
        ts = int(data.get("fetched_at_ts", 0))
        return max(0, int(time.time()) - ts) if ts > 0 else None
    except Exception:
        return None


# ─────────────────────────────────────────────────────────────────────────────
# Background refresh loop — call from main.py lifespan
# ─────────────────────────────────────────────────────────────────────────────

async def refresh_loop(redis: aioredis.Redis) -> None:
    """Refresh every market's option chain on a 60-second cadence during writable hours.

    Loops forever; cancel via task.cancel() on shutdown.
    Each cycle: check session, fetch token, hit Dhan REST per market, store.

    First iteration fires IMMEDIATELY (no initial sleep) so cold-start latency
    is dominated by the REST round-trip (~5–8s for 3 markets), not the loop
    interval.  Steady-state then refreshes every 60s.
    """
    log.info("dhan_chain_cache: refresh loop started (interval=%ds)", _REFRESH_INTERVAL_SEC)
    first_iter = True
    while True:
        try:
            if MarketClock.allows_signal_write():
                token = await dhan_token_store.get_token()
                if not token:
                    log.debug("dhan_chain_cache: no token — skipping cycle")
                else:
                    await _refresh_all(redis, token)
            # Outside writable hours: cache stays as-is until TTL.
        except Exception:
            log.exception("dhan_chain_cache: refresh cycle error")
        # First iter already fired above; subsequent iters sleep then retry.
        await asyncio.sleep(_REFRESH_INTERVAL_SEC)
        first_iter = False


async def refresh_now(redis: aioredis.Redis) -> bool:
    """Out-of-band immediate refresh.  Used right after admin rotates the
    Dhan token — no point waiting 60s for the next scheduled tick.

    Returns True if a refresh actually ran (market writable + token present).
    """
    if not MarketClock.allows_signal_write():
        log.info("dhan_chain_cache: refresh_now skipped — market not writable")
        return False
    token = await dhan_token_store.get_token()
    if not token:
        log.info("dhan_chain_cache: refresh_now skipped — no token")
        return False
    try:
        await _refresh_all(redis, token)
        return True
    except Exception:
        log.exception("dhan_chain_cache: refresh_now failed")
        return False


_missing_client_id_warned = False


async def _refresh_all(redis: aioredis.Redis, token: str) -> None:
    """Fetch + store chain for every supported market.  Per-market failure isolated."""
    global _missing_client_id_warned
    client_id = os.getenv("DHAN_CLIENT_ID")
    if not client_id:
        if not _missing_client_id_warned:
            log.warning(
                "dhan_chain_cache: DHAN_CLIENT_ID unset — chain refresh disabled. "
                "Add it to backend/.env.secrets and restart, then re-run the launcher. "
                "(Suppressing this message; will not repeat until restart.)"
            )
            _missing_client_id_warned = True
        return
    # Reset the warn flag so a later removal of the env var would re-warn once
    _missing_client_id_warned = False

    headers = {
        "access-token": token,
        "client-id":    client_id,
        "Content-Type": "application/json",
    }
    async with httpx.AsyncClient(
        base_url=_DHAN_REST_BASE,
        headers=headers,
        timeout=_HTTP_TIMEOUT,
    ) as http:
        # Dhan rate-limits the option chain endpoint at ~1 req/3s per IP across
        # all markets.  Pace ourselves with 3.5s gaps to stay well clear of 429s.
        for idx, (market_id, underlying) in enumerate(_MARKET_TO_UNDERLYING.items()):
            if idx > 0:
                await asyncio.sleep(3.5)
            try:
                expiry = await _next_expiry(http, underlying)
                if not expiry:
                    log.warning("dhan_chain_cache: no expiry for %s", market_id)
                    continue
                resp = await http.post("/optionchain", json={
                    "UnderlyingScrip": _underlying_scrip(underlying),
                    "UnderlyingSeg":   _underlying_seg(underlying),
                    "Expiry":          expiry.strftime("%Y-%m-%d"),
                })
                resp.raise_for_status()
                chain_resp = resp.json()
                chain = _flatten_chain(chain_resp)
                if not chain:
                    log.warning("dhan_chain_cache: empty chain for %s", market_id)
                    continue
                payload = {"fetched_at_ts": int(time.time()), "chain": chain}
                await redis.setex(_key(market_id), _CACHE_TTL_SEC, json.dumps(payload))
                log.info("dhan_chain_cache: stored %d strikes for %s",
                         len(chain), market_id)

                # CP7: bridge to engine pipeline — populate ChainBuffer so the
                # Igrix engines actually run on this data.  Spot comes from the
                # response when available, else from cache (set by the WS adapter).
                spot = _extract_spot(chain_resp) or await _fallback_spot(redis, market_id)
                days_to_expiry = max(0, (expiry - date.today()).days)
                if spot > 0:
                    try:
                        from .chain_bridge import apply_chain_to_buffer
                        apply_chain_to_buffer(
                            market_id=market_id,
                            spot=spot,
                            futures_near=spot,   # use spot as proxy until futures wired
                            rows=chain,
                            days_to_expiry=days_to_expiry,
                        )
                    except Exception:
                        log.exception("dhan_chain_cache: bridge to engine failed for %s",
                                      market_id)
            except Exception as e:
                log.warning("dhan_chain_cache: %s refresh failed — %s", market_id, e)


async def _next_expiry(http: httpx.AsyncClient, underlying: str) -> date | None:
    """Pick the nearest non-past expiry from Dhan's expiry list."""
    try:
        r = await http.post("/optionchain/expirylist", json={
            "UnderlyingScrip": _underlying_scrip(underlying),
            "UnderlyingSeg":   _underlying_seg(underlying),
        })
        r.raise_for_status()
        expiries = (r.json() or {}).get("data", []) or []
        today = date.today()
        for s in expiries:
            try:
                d = date.fromisoformat(s)
                if d >= today:
                    return d
            except (TypeError, ValueError):
                continue
    except Exception as e:
        log.debug("dhan_chain_cache: expiry list failed for %s — %s", underlying, e)
    # Fallback: next Thursday (NIFTY/BANKNIFTY weekly) — caller may still try.
    today = date.today()
    days_ahead = (3 - today.weekday()) % 7   # Thursday=3
    return today + timedelta(days=days_ahead or 7)


def _underlying_scrip(underlying: str) -> int:
    # Dhan UnderlyingScrip IDs for index option chains.  Source: Dhan v2 API
    # scrip master.  NIFTY=13, BANKNIFTY=25, SENSEX=51 (BSE).
    return {"NIFTY": 13, "BANKNIFTY": 25, "SENSEX": 51}.get(underlying, 13)


def _underlying_seg(underlying: str) -> str:
    # Index options use the IDX_I (Index) segment, NOT NSE_EQ/BSE_EQ.  Sending
    # the equity segment returns a meaningless chain (spot=~7220 was the
    # tell-tale symptom — that was a small-cap stock, not the NIFTY index).
    return "IDX_I"


def _extract_spot(chain_resp: dict) -> float:
    """Dhan's option chain response carries the underlying spot.  Defensive read."""
    data = (chain_resp or {}).get("data", {})
    for key in ("last_price", "underlying_value", "underlyingValue", "spot"):
        v = data.get(key)
        if v is not None:
            try:
                return float(v)
            except (TypeError, ValueError):
                continue
    return 0.0


async def _fallback_spot(redis: aioredis.Redis, market_id: str) -> float:
    """If Dhan's response didn't carry spot, fall back to whatever the engine
    already has (last UMSV write or last index tick).  Returns 0 if nothing
    is available yet — bridge will then no-op gracefully."""
    try:
        from .umsv_store import UMSVStore
        store = UMSVStore(redis)
        umsv = await store.get(market_id)
        if umsv:
            return float(umsv.get("spot", 0) or 0)
    except Exception:
        pass
    return 0.0


def _flatten_chain(resp: dict[str, Any]) -> list[dict[str, Any]]:
    """Dhan chain response → list of normalized strike rows.

    We extract EVERYTHING Dhan offers, including their pre-computed Greeks.
    The chain_bridge prefers Dhan's Greeks over Black-Scholes; the bridge
    only falls back to BS when Dhan returns null for a particular leg.

    Per-leg Dhan fields captured (CE and PE each):
      last_price, oi, volume, previous_close_price, previous_oi, previous_volume,
      top_bid_price, top_bid_quantity, top_ask_price, top_ask_quantity,
      implied_volatility, greeks.{delta, gamma, theta, vega}
    """
    data = (resp or {}).get("data", {})
    oc = data.get("oc") or data.get("optionChain") or {}
    rows: list[dict[str, Any]] = []

    def _f(d: dict, k: str, default: float = 0.0) -> float:
        v = d.get(k)
        try:
            return float(v) if v is not None else default
        except (TypeError, ValueError):
            return default

    def _i(d: dict, k: str, default: int = 0) -> int:
        v = d.get(k)
        try:
            return int(v) if v is not None else default
        except (TypeError, ValueError):
            return default

    for strike_str, legs in oc.items():
        try:
            strike = float(strike_str)
        except (TypeError, ValueError):
            continue
        if strike <= 0:
            continue

        ce = legs.get("ce") or {}
        pe = legs.get("pe") or {}
        ce_greeks = ce.get("greeks") or {}
        pe_greeks = pe.get("greeks") or {}

        rows.append({
            "strike":           strike,

            # ── Call side ─────────────────────────────────────────────────
            "call_ltp":         _f(ce, "last_price"),
            "call_oi":          _i(ce, "oi"),
            "call_volume":      _i(ce, "volume"),
            "call_prev_close":  _f(ce, "previous_close_price"),
            "call_prev_oi":     _i(ce, "previous_oi"),
            "call_prev_volume": _i(ce, "previous_volume"),
            "call_bid":         _f(ce, "top_bid_price"),
            "call_bid_qty":     _i(ce, "top_bid_quantity"),
            "call_ask":         _f(ce, "top_ask_price"),
            "call_ask_qty":     _i(ce, "top_ask_quantity"),
            "call_iv":          _f(ce, "implied_volatility"),
            # Dhan-computed Greeks (None when absent → bridge falls back to BS)
            "call_delta":       ce_greeks.get("delta"),
            "call_gamma":       ce_greeks.get("gamma"),
            "call_theta":       ce_greeks.get("theta"),
            "call_vega":        ce_greeks.get("vega"),

            # ── Put side ──────────────────────────────────────────────────
            "put_ltp":          _f(pe, "last_price"),
            "put_oi":           _i(pe, "oi"),
            "put_volume":       _i(pe, "volume"),
            "put_prev_close":   _f(pe, "previous_close_price"),
            "put_prev_oi":      _i(pe, "previous_oi"),
            "put_prev_volume":  _i(pe, "previous_volume"),
            "put_bid":          _f(pe, "top_bid_price"),
            "put_bid_qty":      _i(pe, "top_bid_quantity"),
            "put_ask":          _f(pe, "top_ask_price"),
            "put_ask_qty":      _i(pe, "top_ask_quantity"),
            "put_iv":           _f(pe, "implied_volatility"),
            "put_delta":        pe_greeks.get("delta"),
            "put_gamma":        pe_greeks.get("gamma"),
            "put_theta":        pe_greeks.get("theta"),
            "put_vega":         pe_greeks.get("vega"),
        })
    rows.sort(key=lambda r: r["strike"])
    return rows
