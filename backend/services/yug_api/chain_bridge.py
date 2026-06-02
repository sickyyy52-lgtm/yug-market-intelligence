"""CP7 — Bridge from Dhan REST option chain → ChainBuffer (engine input).

The Igrix engine pipeline runs on `ChainBuffer.snapshot()` which requires
both spot AND option legs.  The WebSocket adapter currently only delivers
INDEX ticks (spot), so `_legs` stays empty and the engine cycle skips
every market.

This module closes the gap.  After `dhan_chain_cache._refresh_all()` stores
a fresh chain in Redis, we:

  1. Read the flattened rows back
  2. Compute per-strike Greeks via Black-Scholes (Dhan's chain may or may
     not include them — we always compute consistent values ourselves)
  3. Populate ChainBuffer._legs with proper OptionLeg objects
  4. Update _spot and _futures_near

The engine cycle (running every 2s) then sees `has_data() == True` and
the full Igrix pipeline runs on real Dhan data.

Public API:
  apply_chain_to_buffer(market_id, spot, futures, rows, *, iv_default_pct)
    → True if applied successfully
"""
from __future__ import annotations

import logging
import math
import time

from services.igrix_engines.models import OptionLeg
from services.igrix_ingestor.chain_buffer import get_buffer

log = logging.getLogger(__name__)

# ── BS constants (match greeks/calculator.py) ────────────────────────────────
_RISK_FREE_RATE = 0.065         # India 10Y G-Sec, approximate
_TRADING_DAYS = 252
_DEFAULT_IV_PCT = 14.0          # Used only when chain row has no IV
_MIN_DAYS_TO_EXPIRY = 0.5       # Avoid div-by-zero on expiry day


def apply_chain_to_buffer(
    market_id: str,
    spot: float,
    futures_near: float,
    rows: list[dict],
    *,
    days_to_expiry: int,
    iv_default_pct: float = _DEFAULT_IV_PCT,
    tick_size: float = 0.05,
) -> bool:
    """Push a freshly-fetched Dhan option chain into the engine's ChainBuffer.

    Returns True on success.  Returns False (logged at debug) on no-op cases
    like empty rows or zero spot — the engine cycle handles missing data
    gracefully via `buf.has_data()`.

    Each row is expected to have at minimum:
      strike, call_ltp, put_ltp, call_oi, put_oi, call_iv, put_iv
    (extras are ignored; missing values are zeroed.)
    """
    if not rows or spot <= 0:
        log.debug("chain_bridge[%s]: skipping — rows=%d spot=%s",
                  market_id, len(rows), spot)
        return False

    buf = get_buffer(market_id)
    t_years = max(_MIN_DAYS_TO_EXPIRY, days_to_expiry) / _TRADING_DAYS

    # Update spot/futures directly (these would normally come from INDEX ticks)
    buf._spot = float(spot)
    buf._futures_near = float(futures_near) if futures_near > 0 else float(spot)

    # Build a fresh _legs dict, preserving prev_* fields from the existing
    # legs for velocity computation (ECF, MSE need this).
    new_legs: dict[float, OptionLeg] = {}
    for row in rows:
        try:
            strike = float(row["strike"])
            if strike <= 0:
                continue

            call_iv = _safe_iv(row.get("call_iv"), iv_default_pct)
            put_iv = _safe_iv(row.get("put_iv"), iv_default_pct)

            # Prefer Dhan's pre-computed Greeks when present; fall back to
            # local Black-Scholes only when Dhan returns null (e.g. far OTM
            # strikes with no trades, illiquid expiries).
            call_g = _pick_greeks(row, "call", spot, strike, call_iv, t_years)
            put_g  = _pick_greeks(row, "put",  spot, strike, put_iv,  t_years)

            # Preserve prev_* from existing leg if we've seen this strike before
            existing = buf._legs.get(strike)
            prev_oi_call = existing.oi_call if existing else 0.0
            prev_oi_put = existing.oi_put if existing else 0.0
            prev_vol_call = existing.volume_call if existing else 0.0
            prev_vol_put = existing.volume_put if existing else 0.0
            prev_ltp_call = existing.ltp_call if existing else 0.0
            prev_ltp_put = existing.ltp_put if existing else 0.0

            call_ltp = float(row.get("call_ltp", 0) or 0)
            put_ltp = float(row.get("put_ltp", 0) or 0)
            call_oi = float(row.get("call_oi", 0) or 0)
            put_oi = float(row.get("put_oi", 0) or 0)
            call_vol = float(row.get("call_volume", 0) or 0)
            put_vol = float(row.get("put_volume", 0) or 0)

            # Prefer Dhan's real bid/ask quotes; fall back to LTP±tick_size
            call_bid = float(row.get("call_bid") or 0) or max(0.0, call_ltp - tick_size)
            call_ask = float(row.get("call_ask") or 0) or (call_ltp + tick_size)
            put_bid  = float(row.get("put_bid")  or 0) or max(0.0, put_ltp - tick_size)
            put_ask  = float(row.get("put_ask")  or 0) or (put_ltp + tick_size)

            new_legs[strike] = OptionLeg(
                strike=strike,
                # Call side
                gamma_call=call_g["gamma"],
                oi_call=call_oi,
                iv_call=call_iv / 100.0,        # store as fraction (engines expect 0.14 not 14)
                delta_call=call_g["delta"],
                theta_call=call_g["theta"],
                ltp_call=call_ltp,
                bid_call=call_bid,
                ask_call=call_ask,
                volume_call=call_vol,
                ofi_call=0.0,                   # OFI not directly returned by Dhan
                # Put side
                gamma_put=put_g["gamma"],
                oi_put=put_oi,
                iv_put=put_iv / 100.0,
                delta_put=put_g["delta"],
                theta_put=put_g["theta"],
                ltp_put=put_ltp,
                bid_put=put_bid,
                ask_put=put_ask,
                volume_put=put_vol,
                ofi_put=0.0,
                # Prev fields for velocity (ECF/MSE)
                prev_oi_call=prev_oi_call,
                prev_oi_put=prev_oi_put,
                prev_volume_call=prev_vol_call,
                prev_volume_put=prev_vol_put,
                prev_ltp_call=prev_ltp_call,
                prev_ltp_put=prev_ltp_put,
            )
        except (TypeError, ValueError, KeyError) as e:
            log.debug("chain_bridge[%s]: skipping bad row %s — %s",
                      market_id, row.get("strike"), e)
            continue

    if not new_legs:
        log.warning("chain_bridge[%s]: no valid legs from %d rows", market_id, len(rows))
        return False

    buf._legs = new_legs
    # Record a synthetic "volume tick" so the rolling 60s window has data.
    # We add the total session volume divided across the strikes — rough but
    # correct directionally for the MSE engine.
    total_volume = sum(leg.total_volume for leg in new_legs.values())
    if total_volume > 0:
        buf._volume_ring.append((time.time(), total_volume))
        buf._total_volume_60s = total_volume

    log.info("chain_bridge[%s]: applied %d legs, spot=%.2f, total_volume=%d",
             market_id, len(new_legs), spot, int(total_volume))
    return True


# ─────────────────────────────────────────────────────────────────────────────
# Black-Scholes helpers (lean — only what we need per-strike)
# ─────────────────────────────────────────────────────────────────────────────

def _norm_cdf(x: float) -> float:
    return 0.5 * (1 + math.erf(x / math.sqrt(2)))


def _norm_pdf(x: float) -> float:
    return math.exp(-0.5 * x * x) / math.sqrt(2 * math.pi)


def _greeks_at_strike(
    spot: float,
    strike: float,
    iv_pct: float,
    t_years: float,
    *,
    side: str,
) -> dict[str, float]:
    """Return {delta, gamma, theta} for one side (call or put) at one strike."""
    if iv_pct <= 0 or t_years <= 0 or spot <= 0 or strike <= 0:
        return {"delta": 0.0, "gamma": 0.0, "theta": 0.0}

    iv = iv_pct / 100.0
    sqrt_t = math.sqrt(t_years)
    d1 = (math.log(spot / strike) + (_RISK_FREE_RATE + 0.5 * iv * iv) * t_years) / (iv * sqrt_t)
    d2 = d1 - iv * sqrt_t

    gamma = _norm_pdf(d1) / (spot * iv * sqrt_t)

    if side == "call":
        delta = _norm_cdf(d1)
        theta_per_year = (
            -(spot * iv * _norm_pdf(d1)) / (2 * sqrt_t)
            - _RISK_FREE_RATE * strike * math.exp(-_RISK_FREE_RATE * t_years) * _norm_cdf(d2)
        )
    else:  # put
        delta = _norm_cdf(d1) - 1.0
        theta_per_year = (
            -(spot * iv * _norm_pdf(d1)) / (2 * sqrt_t)
            + _RISK_FREE_RATE * strike * math.exp(-_RISK_FREE_RATE * t_years) * _norm_cdf(-d2)
        )

    theta_per_day = theta_per_year / _TRADING_DAYS

    return {"delta": delta, "gamma": gamma, "theta": theta_per_day}


def _safe_iv(raw, default_pct: float) -> float:
    """Coerce IV input to a valid percent, falling back to default."""
    try:
        v = float(raw or 0)
        if 1 <= v <= 200:   # plausible IV range in percent
            return v
    except (TypeError, ValueError):
        pass
    return default_pct


def _pick_greeks(
    row: dict,
    side: str,
    spot: float,
    strike: float,
    iv_pct: float,
    t_years: float,
) -> dict[str, float]:
    """Prefer Dhan's pre-computed Greeks; fall back to local BS when absent.

    Returns {delta, gamma, theta} in the same units our engines expect.
    """
    dhan_delta = row.get(f"{side}_delta")
    dhan_gamma = row.get(f"{side}_gamma")
    dhan_theta = row.get(f"{side}_theta")

    have_all_dhan = (
        dhan_delta is not None and dhan_gamma is not None and dhan_theta is not None
    )
    if have_all_dhan:
        try:
            return {
                "delta": float(dhan_delta),
                "gamma": float(dhan_gamma),
                # Dhan returns theta per day already
                "theta": float(dhan_theta),
            }
        except (TypeError, ValueError):
            pass
    # Fallback path — same BS math as before
    return _greeks_at_strike(spot, strike, iv_pct, t_years, side=side)
