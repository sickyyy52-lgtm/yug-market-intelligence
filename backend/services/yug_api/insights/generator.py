"""Daily insight generator — runs once at 15:45 IST, locks for 24 h.

Pipeline per market:
  1. Gather today's factual snapshot (UMSV, Greeks, IV rank, OI, news).
  2. Build a calm, numbers-free prompt that tells Gemini what *narrative*
     to produce.  All numbers stay in our own data layer.
  3. Call Gemini with strict JSON schema → validate.
  4. If success → cache.  If failure → cache a static fallback so the
     screen is never empty.

Anti-fluctuation guarantee: the cache key is today's IST date.  Multiple
invocations on the same day overwrite the same key with (likely identical)
content; the read endpoint serves whichever is current.  We never delete
mid-day — once locked, it's locked.
"""
from __future__ import annotations

import logging
from typing import Any

import redis.asyncio as aioredis

from ..greeks import compute_greeks_snapshot, get_iv_history, get_oi_tracker
from ..llm import generate_structured, is_configured
from ..mbp_registry import get_profile
from .cache import MARKETS, store_insights, today_key_part

log = logging.getLogger(__name__)


# ── Schema enforced by Gemini's responseSchema parameter ─────────────────────
INSIGHT_SCHEMA: dict[str, Any] = {
    "type": "OBJECT",
    "properties": {
        "headline": {
            "type": "STRING",
            "description": "One short sentence (<=18 words) describing today.",
        },
        "what_today": {
            "type": "ARRAY",
            "items": {"type": "STRING"},
            "description": "2 to 3 short bullets describing today's character.",
            "minItems": 2,
            "maxItems": 3,
        },
        "what_to_watch": {
            "type": "ARRAY",
            "items": {"type": "STRING"},
            "description": "2 to 3 short bullets for the next session.",
            "minItems": 2,
            "maxItems": 3,
        },
        "concept": {
            "type": "OBJECT",
            "properties": {
                "title": {"type": "STRING"},
                "body":  {"type": "STRING",
                          "description": "A short paragraph (<=80 words)."},
            },
            "required": ["title", "body"],
        },
    },
    "required": ["headline", "what_today", "what_to_watch", "concept"],
}


# ─────────────────────────────────────────────────────────────────────────────
# Public entry
# ─────────────────────────────────────────────────────────────────────────────

async def generate_for_today(
    redis: aioredis.Redis,
    umsv_store,
    *,
    force: bool = False,
) -> dict[str, str]:
    """Generate (or re-generate) today's insight for every market.

    Returns a summary dict: { market: "gemini_locked" | "static_fallback" }.
    Safe to call on boot — idempotent within the day.

    The 3 markets are processed with a small delay between them to stay well
    under Gemini's free-tier rate limit (30 RPM on flash-lite).
    """
    import asyncio
    summary: dict[str, str] = {}
    for idx, market in enumerate(MARKETS):
        if idx > 0:
            await asyncio.sleep(2)   # gentle stagger — 3 markets across ~4 seconds
        try:
            insight = await _build_one(redis, umsv_store, market)
        except Exception:
            log.exception("insights: build failed for %s — using static", market)
            insight = _static_fallback(market)
        await store_insights(redis, market, insight)
        summary[market] = insight["source"]
        log.info("insights: %s → %s (headline=%s)",
                 market, insight["source"], insight["headline"][:60])
    return summary


# ─────────────────────────────────────────────────────────────────────────────
# Per-market build
# ─────────────────────────────────────────────────────────────────────────────

async def _build_one(
    redis: aioredis.Redis,
    umsv_store,
    market: str,
) -> dict[str, Any]:
    profile = get_profile(market)
    umsv = await umsv_store.get(market) or {}
    spot = float(umsv.get("spot", profile.spot_baseline))
    state = str(umsv.get("signal_state", "NEUTRAL"))
    vol = str(umsv.get("vol_regime_label", "Calm"))

    # Gather context — these are the qualitative labels Gemini may use.
    greeks = compute_greeks_snapshot(market, spot)
    iv_band = _iv_band_label(greeks.iv_used_pct, await _safe_iv_rank(market, greeks.iv_used_pct))
    oi_label = await _oi_qualitative(market, spot)

    if not is_configured():
        log.debug("insights: GEMINI_API_KEY missing — static for %s", market)
        return _static_fallback(market, state=state, vol=vol)

    prompt = _build_prompt(
        market_display=profile.display_name,
        state=state,
        vol_label=vol,
        iv_band=iv_band,
        oi_label=oi_label,
    )
    result = await generate_structured(prompt, INSIGHT_SCHEMA)

    if not _passes_validation(result):
        log.warning("insights: validation failed for %s — using static", market)
        return _static_fallback(market, state=state, vol=vol)

    # Type checker hint — _passes_validation already proved result is a dict
    assert result is not None
    return {
        "headline":      result["headline"].strip(),
        "what_today":    [s.strip() for s in result["what_today"]],
        "what_to_watch": [s.strip() for s in result["what_to_watch"]],
        "concept":       {
            "title": result["concept"]["title"].strip(),
            "body":  result["concept"]["body"].strip(),
        },
        "source":        "gemini_locked",
    }


# ─────────────────────────────────────────────────────────────────────────────
# Validation — provenance + schema
# ─────────────────────────────────────────────────────────────────────────────

import re

_NUMBER_RX = re.compile(r"\b\d[\d,\.]*\b")


def _passes_validation(result: dict[str, Any] | None) -> bool:
    """Reject any output that:
      · is None / not a dict
      · contains numeric tokens (we own the numbers, Gemini doesn't)
      · violates the basic shape we asked for
    """
    if not isinstance(result, dict):
        return False
    required = ("headline", "what_today", "what_to_watch", "concept")
    if not all(k in result for k in required):
        return False
    if not isinstance(result["concept"], dict) or "title" not in result["concept"] \
            or "body" not in result["concept"]:
        return False

    # Numeric provenance: Gemini must not include numbers in any text field.
    # Years (2020-2099) are tolerated since they're not "data" claims.
    def has_data_number(s: str) -> bool:
        for m in _NUMBER_RX.finditer(s):
            tok = m.group(0)
            # Whitelist plain years
            if re.fullmatch(r"20\d{2}", tok):
                continue
            return True
        return False

    texts: list[str] = [result["headline"], result["concept"]["title"],
                        result["concept"]["body"]]
    texts.extend(result["what_today"])
    texts.extend(result["what_to_watch"])
    return not any(has_data_number(t) for t in texts)


# ─────────────────────────────────────────────────────────────────────────────
# Prompt — calm, narrative-only, explicitly forbids numbers
# ─────────────────────────────────────────────────────────────────────────────

_PROMPT_TEMPLATE = """You are writing a calm, plain-English market read for an Indian retail derivatives trader.

CONTEXT (these are qualitative labels — do NOT echo numbers):
- Market: {market_display}
- Today's signal state: {state}
- Volatility character: {vol_label}
- Implied volatility band: {iv_band}
- Open interest character: {oi_label}

STRICT RULES:
1. Do NOT include any numbers, percentages, strike prices, premiums, or quantitative figures.
2. Use ONLY qualitative words: calm, choppy, balanced, leaning up, leaning down, elevated, suppressed, etc.
3. Write in calm, plain English. No jargon. No fear-inducing language. No hype.
4. The user owns the complexity; you give them clarity.
5. Each bullet ≤ 22 words. Headline ≤ 18 words. Concept body ≤ 80 words.
6. Don't predict prices. Don't give buy/sell calls. Describe character, not numbers.

PRODUCE a JSON object with:
- headline:     one sentence describing today's character of the market
- what_today:   2-3 short bullets explaining the day's character
- what_to_watch: 2-3 short bullets for what the trader should keep an eye on next session
- concept:      {{title, body}} — one relevant trading-psychology or market-structure concept
                that fits today (e.g. "Why range days reward patience").

Return ONLY valid JSON. No markdown, no commentary."""


def _build_prompt(*, market_display: str, state: str, vol_label: str,
                  iv_band: str, oi_label: str) -> str:
    return _PROMPT_TEMPLATE.format(
        market_display=market_display,
        state=_state_label(state),
        vol_label=vol_label,
        iv_band=iv_band,
        oi_label=oi_label,
    )


# ─────────────────────────────────────────────────────────────────────────────
# Static fallback — used when Gemini key absent / call fails / validation fails
# ─────────────────────────────────────────────────────────────────────────────

def _static_fallback(market: str, *, state: str = "NEUTRAL",
                     vol: str = "Calm") -> dict[str, Any]:
    # Note: deliberately number-free so it passes the same validation gate
    # Gemini outputs do.  Display names that contain digits (e.g. "Nifty 50")
    # are avoided in favour of short qualitative phrases.
    state_label = _state_label(state)
    return {
        "headline":    f"The market is in a {state_label} character today.",
        "what_today": [
            f"Yug reads today as {state_label} with {vol.lower()} undertone.",
            "Stay disciplined to size — the read does not change minute by minute.",
            "When in doubt, smaller positions beat bigger convictions.",
        ],
        "what_to_watch": [
            "Tomorrow's opening tone matters more than any single tick.",
            "Watch for a clean break of today's comfort range before adding size.",
        ],
        "concept": {
            "title": "Why patience beats prediction",
            "body": (
                "Markets reward those who wait for clarity over those who guess. "
                "Today's read is one data point in a sequence. The discipline is to "
                "act on confirmed shifts, not on every flicker of price."
            ),
        },
        "source": "static_fallback",
    }


# ─────────────────────────────────────────────────────────────────────────────
# Helpers
# ─────────────────────────────────────────────────────────────────────────────

def _state_label(state: str) -> str:
    return {
        "BULLISH": "leaning up",
        "BEARISH": "leaning down",
        "NEUTRAL": "balanced",
        "STAND_ASIDE": "undecided",
    }.get(state.upper(), "balanced")


def _iv_band_label(iv_pct: float, rank) -> str:
    if rank and getattr(rank, "samples_count", 0) > 0:
        p = rank.rank_percentile
        if p >= 75:
            return "elevated"
        if p <= 25:
            return "suppressed"
        return "average"
    if iv_pct >= 18:
        return "elevated"
    if iv_pct <= 11:
        return "suppressed"
    return "average"


async def _safe_iv_rank(market: str, iv_pct: float):
    try:
        return await get_iv_history().get_rank(market, iv_pct)
    except Exception:
        return None


async def _oi_qualitative(market: str, spot: float) -> str:
    try:
        oi = await get_oi_tracker().read_today(market, spot)
    except Exception:
        return "balanced"
    if not oi or not getattr(oi, "pcr", None):
        return "balanced"
    pcr = oi.pcr
    if pcr > 1.3:
        return "put-heavy (support being defended)"
    if pcr < 0.7:
        return "call-heavy (resistance being defended)"
    return "balanced"
