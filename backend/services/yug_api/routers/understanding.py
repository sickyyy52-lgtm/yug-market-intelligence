"""GET /api/v1/understanding/{market} — what's happening, in plain English.

CP4 upgrade: glossary values are now REAL measurements (per-market Greeks
via Black-Scholes, IV Rank from 30-day history, OI concentration around
spot).  Each value carries a `provenance` label so the frontend can render
"live · just now" / "as of Friday's close" / "demo data" tags honestly.

Weekend mode: returns a "Concept of the week" curated from the WeekRecord,
plus the glossary with frozen Friday-close values clearly labelled.

Promise: a user understands today's market in ~60 seconds.
"""
from __future__ import annotations

import time

from fastapi import APIRouter, Depends, HTTPException, Request

from ..auth.dependencies import JWTClaims, get_current_user
from ..dhan_chain_cache import cache_age_sec, read_cached_chain
from ..greeks import (
    GreeksSnapshot, compute_greeks_snapshot,
    describe_provenance, get_iv_history, get_oi_tracker,
)
from ..greeks.provenance import DataProvenance, current_provenance
from ..insights import read_insights
from ..market_session import MarketClock, SessionState
from ..mbp_registry import MarketProfile, get_profile

router = APIRouter(tags=["understanding"])

VALID_MARKETS = {"NIFTY_INDEX", "BANKNIFTY_INDEX", "SENSEX_INDEX"}


@router.get("/understanding/{market}")
async def get_understanding(
    market: str,
    request: Request,
    _claims: JWTClaims = Depends(get_current_user),
):
    if market not in VALID_MARKETS:
        raise HTTPException(status_code=400, detail=f"Unknown market: {market}")

    profile = get_profile(market)
    umsv = await request.app.state.umsv_store.get(market)

    # Honest-by-default: no real spot → return feed-unavailable response.
    # Greeks, IV rank, and OI all depend on a real spot price, so without it
    # every number on this screen would be fabricated.
    if not umsv or not float(umsv.get("spot") or 0):
        return {
            "market":         market,
            "market_display": profile.display_name,
            "mode":           "feed_unavailable",
            "message": (
                "Live market feed is not available right now. "
                "Greeks, IV, and OI need a real spot price to be meaningful. "
                "Rotate the Dhan access token at /settings/dhan-token "
                "or wait for the feed to reconnect."
            ),
            "session_state":  MarketClock.current_state().value,
            "last_updated_ts": int(time.time()),
        }

    spot = float(umsv["spot"])
    fallback_low, fallback_high = profile.comfort_range_for(spot)
    cr_low  = float(umsv.get("comfort_range_low",  fallback_low))
    cr_high = float(umsv.get("comfort_range_high", fallback_high))
    state   = umsv.get("signal_state", "NEUTRAL")
    vol     = umsv.get("vol_regime_label", "Calm")

    session_state = MarketClock.current_state()

    # ── Compute the measurements (Greeks, IV Rank, OI) ────────────────────
    # Prefer the live Dhan option chain when cached.  When absent (cold start,
    # weekend, token expiry), compute_greeks_snapshot() falls back to its
    # synthesised path automatically.
    live_chain = await read_cached_chain(request.app.state.redis, market)
    chain_age = await cache_age_sec(request.app.state.redis, market)
    greeks = compute_greeks_snapshot(
        market, spot,
        option_chain=live_chain,
        dev_mode=False if live_chain else None,
    )

    # When the chain is live AND fresh (≤2 min old), surface provenance as LIVE
    # so the frontend stops labelling real Dhan-backed Greeks as "demo data".
    if live_chain and chain_age is not None and chain_age < 120:
        provenance = DataProvenance.LIVE
    else:
        provenance = current_provenance()
    iv_rank_obj = await _safe_iv_rank(market, greeks.iv_used_pct)
    oi_obj      = await _safe_oi_snapshot(market, spot)

    # ── Daily-locked insight (read-only, never triggers Gemini) ──────────
    # Generated 15:45 IST by the scheduler; every user sees the same content.
    insight = await read_insights(request.app.state.redis, market)

    body: dict = {
        "market": market,
        "market_display": profile.display_name,
        "today_state": state,
        "vol_regime": vol,

        "session_state": session_state.value,
        "provenance": provenance.value,
        "provenance_label": describe_provenance(provenance),
        "last_updated_ts": int(time.time()),

        # Live, factual headline + behaviours stay as before (these never
        # touch Gemini — they're rule-based from our own data).
        "headline": _headline(state, vol, profile.display_name),
        "behaviours": _behaviours(state, vol, cr_low, cr_high),

        # CP7: locked daily insight (Gemini or static fallback)
        "daily_insight": insight,

        # CP4: glossary now uses real Greeks/IV/OI with provenance per entry
        "glossary": _glossary(profile, umsv, spot, cr_low, cr_high,
                              greeks, iv_rank_obj, oi_obj, provenance),

        # CP4: Greeks raw snapshot (frontend may use these for advanced views)
        "greeks_snapshot": _greeks_to_dict(greeks),
        "greeks_source":   "dhan_live" if live_chain else "synthesised",
        "greeks_age_sec":  chain_age,
        "chain_strike_count": len(live_chain) if live_chain else 0,

        # ── Weekend mode: Concept of the week ─────────────────────────────
        "concept_of_week": None,

        "read_time_seconds": 60,
    }

    # On weekend / holiday, attach the Concept of the Week composed from WeekRecord
    if session_state in (SessionState.WEEKEND, SessionState.HOLIDAY):
        body["concept_of_week"] = await _build_concept_of_week()

    return body


# ─────────────────────────────────────────────────────────────────────────────
# Greeks/IV/OI helpers (with graceful fallback if any layer not configured)
# ─────────────────────────────────────────────────────────────────────────────

async def _safe_iv_rank(market: str, iv_pct: float):
    try:
        return await get_iv_history().get_rank(market, iv_pct)
    except RuntimeError:
        return None
    except Exception:
        return None


async def _safe_oi_snapshot(market: str, spot: float):
    try:
        return await get_oi_tracker().read_today(market, spot)
    except RuntimeError:
        return None
    except Exception:
        return None


def _greeks_to_dict(g: GreeksSnapshot) -> dict:
    return {
        "atm_strike":       g.atm_strike,
        "delta_call":       g.delta_call,
        "delta_put":        g.delta_put,
        "gamma":            g.gamma,
        "theta_per_day":    g.theta_per_day,
        "vega":             g.vega,
        "atm_call_premium": g.atm_call_premium,
        "atm_put_premium":  g.atm_put_premium,
        "iv_used_pct":      g.iv_used_pct,
        "days_to_expiry":   g.days_to_expiry,
        "source":           g.source,
    }


# ─────────────────────────────────────────────────────────────────────────────
# Headline + behaviours (unchanged from CP2)
# ─────────────────────────────────────────────────────────────────────────────

def _headline(state: str, vol: str, market_display: str) -> str:
    base = {
        "BULLISH":     f"{market_display} is leaning up today, with calm conditions underneath.",
        "BEARISH":     f"Sellers are in control of {market_display}. Bounces are likely to be sold.",
        "NEUTRAL":     f"{market_display} is range-bound today. Digesting recent moves.",
        "STAND_ASIDE": f"{market_display} is sending mixed signals. The market itself hasn't decided.",
    }.get(state, f"{market_display} is in a measured day.")
    if vol == "Unstable":
        base += " Volatility is unstable — options will move faster than the index."
    return base


def _behaviours(state: str, vol: str, cr_low: float, cr_high: float) -> list[dict]:
    return [
        {
            "title": "How much movement to expect",
            "plain": (
                f"The market is most likely to spend the day between "
                f"{cr_low:,.0f} and {cr_high:,.0f}."
            ),
            "why_it_matters": "This is your reference for what's normal today.",
        },
        {
            "title": "Speed of moves",
            "plain": {
                "Calm":     "Movement today is calm and predictable.",
                "Choppy":   "Movement is choppy — short bursts in both directions are likely.",
                "Unstable": "Movement is unstable — expect surprises in both directions.",
            }.get(vol, "Movement is at a measured pace."),
            "why_it_matters": (
                "When moves are slow, options lose value waiting. "
                "When moves are fast, options re-price quickly — both ways."
            ),
        },
        {
            "title": "Today's character",
            "plain": {
                "BULLISH":     "Today rewards buyers who scale slowly. Direction is your friend.",
                "BEARISH":     "Today rewards patience and small positions on the short side.",
                "NEUTRAL":     "Today rewards range trading — selling premium, not direction.",
                "STAND_ASIDE": "Today rewards staying out. The market needs more time to decide.",
            }.get(state, ""),
            "why_it_matters": "This is the lens to interpret every move today.",
        },
    ]


# ─────────────────────────────────────────────────────────────────────────────
# Glossary — now uses real Greeks/IV/OI values with per-entry provenance
# ─────────────────────────────────────────────────────────────────────────────

def _entry(term: str, today_value: str, plain: str, today_means: str,
           provenance: DataProvenance | None = None) -> dict:
    """Build a glossary entry with optional provenance label."""
    out = {
        "term": term,
        "today_value": today_value,
        "plain": plain,
        "today_means": today_means,
    }
    if provenance is not None:
        out["provenance"] = provenance.value
        out["provenance_label"] = describe_provenance(provenance)
    return out


def _glossary(profile: MarketProfile, umsv: dict, spot: float,
              cr_low: float, cr_high: float,
              greeks: GreeksSnapshot, iv_rank, oi,
              provenance: DataProvenance) -> list[dict]:
    state = umsv.get("signal_state", "NEUTRAL")
    vol_label = umsv.get("vol_regime_label", "Calm")

    # Delta — real per-market value from BS
    delta_text = (
        f"Call ≈ {greeks.delta_call:.2f} · Put ≈ {greeks.delta_put:.2f} (ATM {int(greeks.atm_strike):,})"
    )

    # Gamma — real value, formatted with appropriate precision
    gamma_text = _fmt_gamma(greeks.gamma)

    # Theta — actual rupees per day per ATM contract
    theta_text = (
        f"≈ ₹{abs(greeks.theta_per_day):.1f}/day (ATM call, 1 contract)"
    )

    # Vega — real value per 1% IV move
    vega_text = f"≈ ₹{greeks.vega:.1f} per 1% IV move"

    # IV — real today + IV Rank if history available
    if iv_rank and iv_rank.samples_count > 0:
        iv_text = (
            f"{iv_rank.today_pct:.1f}% (rank {iv_rank.rank_percentile}% · {iv_rank.label})"
        )
        iv_today_means = (
            f"Today's IV sits at the {iv_rank.rank_percentile}th percentile "
            f"of the last {iv_rank.samples_count} sessions "
            f"(range: {iv_rank.min_30d_pct:.1f}–{iv_rank.max_30d_pct:.1f}%). "
            "Higher rank = options are unusually expensive."
        )
    else:
        iv_text = f"{greeks.iv_used_pct:.1f}% (history calibrating)"
        iv_today_means = "Yug is still building the IV history. Rank appears after 10 sessions."

    # OI — real per-market top strikes
    if oi and oi.top_calls and oi.top_puts:
        top_call = oi.top_calls[0]
        top_put  = oi.top_puts[0]
        oi_text  = (
            f"Calls peak {int(top_call.strike):,} ({_fmt_oi(top_call.oi)}) · "
            f"Puts peak {int(top_put.strike):,} ({_fmt_oi(top_put.oi)})"
        )
        oi_today_means = (
            f"Put/Call ratio is {oi.pcr:.2f}. "
            f"Largest OI sits at the {int(top_call.strike):,} call and {int(top_put.strike):,} put — "
            "those strikes act like magnets for price."
        )
    else:
        oi_text = "data not available"
        oi_today_means = "OI concentration will appear once chain data is available."

    # ATM premium
    atm_premium_text = (
        f"Call ₹{greeks.atm_call_premium:.0f} · Put ₹{greeks.atm_put_premium:.0f} "
        f"({greeks.days_to_expiry}d to expiry)"
    )

    return [
        _entry(
            "Beta",
            profile.beta_text(vol_label),
            "How sensitive this index is to broader market moves vs Nifty.",
            f"{profile.short_name}'s beta is {profile.beta_to_nifty:.2f} — "
            + ("the benchmark itself." if profile.beta_to_nifty == 1.0
               else f"{'more' if profile.beta_to_nifty > 1 else 'less'} reactive than Nifty."),
            provenance,
        ),
        _entry(
            "Delta (Δ)",
            delta_text,
            "How much your option's price moves when the index moves by 1 point.",
            f"ATM options on {profile.short_name} move roughly half-for-half with the index. "
            "Deep ITM strikes approach Delta 1; far OTM strikes approach 0.",
            provenance,
        ),
        _entry(
            "Gamma (Γ)",
            gamma_text,
            "How quickly Delta changes — your trade's 'acceleration'.",
            _gamma_meaning_v2(greeks.gamma, profile),
            provenance,
        ),
        _entry(
            "Theta (Θ)",
            theta_text,
            "How much value your option loses every day from time decay alone.",
            f"On {profile.short_name}, an ATM call decays roughly ₹{abs(greeks.theta_per_day):.1f} per day "
            f"with {greeks.days_to_expiry}d to expiry. Decay accelerates into expiry.",
            provenance,
        ),
        _entry(
            "Vega",
            vega_text,
            "How much your option's value changes when volatility rises or falls.",
            "When IV rises 1%, an ATM option's value rises roughly this much. "
            "Higher Vega = more sensitive to vol changes.",
            provenance,
        ),
        _entry(
            "Implied Volatility (IV)",
            iv_text,
            "The market's expectation of how much movement is coming.",
            iv_today_means,
            provenance,
        ),
        _entry(
            "Open Interest (OI)",
            oi_text,
            "How many option contracts are currently open at each strike.",
            oi_today_means,
            provenance,
        ),
        _entry(
            "Volume",
            profile.volume_text(state),
            "How many contracts traded today.",
            "Higher volume = more conviction in the moves. Low volume = treat moves with suspicion.",
            provenance,
        ),
        _entry(
            "Lot size",
            f"{profile.lot_size} ({profile.lot_value_label(spot)})",
            "Smallest position size — how many units of the index 1 contract gives you.",
            f"On {profile.short_name}, 1 lot = {profile.lot_size} units. "
            f"At today's spot, that's {profile.lot_value_label(spot)} notional.",
            # Lot size is structural (not market-data) — always live
            DataProvenance.LIVE,
        ),
        _entry(
            "ATM Premium",
            atm_premium_text,
            "Cost of buying the at-the-money call or put today.",
            "This is the upfront cost. Bigger lot size + higher IV = more capital required.",
            provenance,
        ),
        _entry(
            "Comfort Range",
            f"{cr_low:,.0f} – {cr_high:,.0f}",
            "Where Yug expects price to spend most of the day.",
            f"{profile.short_name} typically moves {profile.typical_daily_move_pct:.2f}% per day. "
            "Inside the range is normal. Breaks of the range are the action.",
            provenance,
        ),
        _entry(
            "Expiry day",
            profile.expiry_day,
            "The day weekly options for this index expire.",
            f"{profile.short_name} weekly options expire on {profile.expiry_day}s. "
            "Premium decay accelerates sharply on expiry day.",
            DataProvenance.LIVE,
        ),
        _entry(
            "Signal State",
            state,
            "Yug's read on today's character: Bullish, Bearish, Neutral, or Stand Aside.",
            "This is the single most important number. Everything else supports it.",
            provenance,
        ),
    ]


# ─────────────────────────────────────────────────────────────────────────────
# Formatting helpers
# ─────────────────────────────────────────────────────────────────────────────

def _fmt_gamma(gamma: float) -> str:
    """Gamma is tiny; show it in a readable way."""
    if gamma >= 0.001:
        return f"{gamma:.4f}"
    return f"{gamma * 1e4:.2f} × 10⁻⁴"


def _fmt_oi(oi: int) -> str:
    if oi >= 100_000:
        return f"{oi/1000:.1f}k contracts"
    if oi >= 1_000:
        return f"{oi/1000:.1f}k contracts"
    return f"{oi} contracts"


def _gamma_meaning_v2(gamma: float, profile: MarketProfile) -> str:
    if gamma > 0.001:
        return (
            f"{profile.short_name} is highly reactive today. "
            "A small index move can cause a big options re-pricing."
        )
    if gamma > 0.0003:
        return (
            f"Moderate sensitivity for {profile.short_name}. "
            "Movements will show in option prices clearly."
        )
    return (
        f"Low sensitivity for {profile.short_name}. "
        "Today is a slow-and-steady day for options."
    )


# ─────────────────────────────────────────────────────────────────────────────
# Concept of the Week (weekend mode)
# ─────────────────────────────────────────────────────────────────────────────

async def _build_concept_of_week() -> dict | None:
    """Pick a deep-dive concept based on what happened this week.

    Reads from Historian's WeekRecord if available.  Returns None if no
    WeekRecord exists yet (first week with Yug).
    """
    try:
        from ..historian import get_historian
        historian = get_historian()
    except RuntimeError:
        return None

    week_rec = await historian.latest_week_record()
    if not week_rec:
        return _generic_concept()

    nifty = week_rec.markets.get("NIFTY_INDEX")
    bn = week_rec.markets.get("BANKNIFTY_INDEX")

    # Choose the most relevant concept based on the week's data
    if bn and nifty and abs(bn.change_pct_week - nifty.change_pct_week) > 1.0:
        return {
            "title": "Why Bank Nifty and Nifty diverge",
            "summary": (
                f"This week Bank Nifty moved {bn.change_pct_week:+.2f}% while "
                f"Nifty moved {nifty.change_pct_week:+.2f}% — a "
                f"{abs(bn.change_pct_week - nifty.change_pct_week):.1f}% spread."
            ),
            "explanation": [
                "Bank Nifty has only 12 banking stocks; Nifty has 50 across sectors.",
                "When banking news dominates (RBI, NPAs, rate decisions), Bank Nifty leads or lags Nifty sharply.",
                "Watch this spread — divergence above 0.5% in a single day is usually a banking-specific signal.",
            ],
            "takeaway": "Trading the spread itself (pair trade) is an option-strategy in volatile weeks.",
        }

    held_total = sum(m.held_count for m in week_rec.markets.values())
    missed_total = sum(m.missed_count for m in week_rec.markets.values())
    if held_total + missed_total > 0 and missed_total > held_total:
        return {
            "title": "Why no signal system is always right",
            "summary": (
                f"Yug missed more days than it held this week "
                f"({missed_total} missed, {held_total} held)."
            ),
            "explanation": [
                "Markets cycle through regimes — what worked last month may not work this month.",
                "A signal system is most valuable when it tells you when NOT to trade, not when it 'predicts' the direction.",
                "Stand Aside days are a feature, not a failure.",
            ],
            "takeaway": "Drawdown weeks are part of every system. The discipline is to keep size honest.",
        }

    return {
        "title": "What Open Interest is telling us right now",
        "summary": "OI concentration shapes where the market 'wants' to be.",
        "explanation": [
            "Large open interest at a strike means a lot of money is parked there.",
            "Big call OI above spot acts as resistance (sellers defend it).",
            "Big put OI below spot acts as support (buyers defend it).",
            "When OI shifts day-over-day, the magnets move with it.",
        ],
        "takeaway": "Glance at the top OI strikes before you trade — they're the levels that matter.",
    }


def _generic_concept() -> dict:
    return {
        "title": "How to use Yug well",
        "summary": "A signal tool is only as good as your discipline with it.",
        "explanation": [
            "Read the morning brief — that's the day's anchor.",
            "Check Clarity once or twice during the day, not constantly.",
            "When Yug says Stand Aside, the trade is the sit-out.",
            "Notifications fire only when the read meaningfully changes.",
        ],
        "takeaway": "Calm beats clever. Yug is built for the calm.",
    }
