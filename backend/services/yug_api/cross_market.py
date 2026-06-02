"""Cross-market alignment analyzer.

Surfaces "are NIFTY / BANKNIFTY / SENSEX agreeing or diverging today?" as
a first-class concept the frontend can render on every screen.

Outputs one of:
  ALIGNED          all three markets share the same displayed signal_state
  PARTIAL          two of three agree
  DIVERGING        the strongest market is in a state opposite to another
  MIXED            no clear pattern

Includes a short human label so the UI doesn't have to translate.
"""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass

from .mbp_registry import all_market_ids

# Order opposites for the "diverging" detection
_OPPOSITES = {
    ("BULLISH", "BEARISH"),
    ("BEARISH", "BULLISH"),
}

_ALL_MARKETS = ("NIFTY_INDEX", "BANKNIFTY_INDEX", "SENSEX_INDEX")


@dataclass
class AlignmentResult:
    kind: str                 # "ALIGNED" | "PARTIAL" | "DIVERGING" | "MIXED"
    label: str                # short user-facing chip text
    detail: str               # one-sentence explanation
    per_market: dict[str, str]  # market_id → displayed signal_state


def analyze(per_market_state: dict[str, str]) -> AlignmentResult:
    """Classify the cross-market alignment given each market's displayed state.

    Markets without a known state are excluded from the analysis.
    """
    # Filter to known markets with valid states
    states = {m: s for m, s in per_market_state.items() if s and m in _ALL_MARKETS}
    if not states:
        return AlignmentResult("MIXED", "No data", "No live signals yet.", {})

    values = list(states.values())
    counts = Counter(values)
    most_common, mc_count = counts.most_common(1)[0]

    # All three agree
    if mc_count == len(values) and len(values) >= 2:
        return AlignmentResult(
            kind="ALIGNED",
            label="All aligned · " + _short(most_common),
            detail=f"All markets read {_short(most_common)} — a higher-conviction setup.",
            per_market=states,
        )

    # Diverging — opposite directional states present
    pairs = {(a, b) for a in values for b in values if a != b}
    has_opposites = any(p in _OPPOSITES for p in pairs)
    if has_opposites:
        # Find which market is the outlier
        outliers = [m for m, s in states.items() if counts[s] == 1]
        outlier_name = _market_short(outliers[0]) if outliers else "one market"
        return AlignmentResult(
            kind="DIVERGING",
            label=f"{outlier_name} diverging",
            detail=f"Markets disagree on direction — pick your spot per index.",
            per_market=states,
        )

    # Two of three agree
    if mc_count == 2 and len(values) == 3:
        outliers = [m for m, s in states.items() if counts[s] == 1]
        outlier_name = _market_short(outliers[0]) if outliers else "one"
        return AlignmentResult(
            kind="PARTIAL",
            label=f"Two of three · {_short(most_common)}",
            detail=f"Two markets read {_short(most_common)}; "
                   f"{outlier_name} is reading differently.",
            per_market=states,
        )

    # Fallback
    return AlignmentResult(
        kind="MIXED",
        label="Mixed reads",
        detail="No clear pattern across markets today.",
        per_market=states,
    )


# ─────────────────────────────────────────────────────────────────────────────

def _short(state: str) -> str:
    return {
        "BULLISH": "Bullish",
        "BEARISH": "Bearish",
        "NEUTRAL": "Neutral",
        "STAND_ASIDE": "Stand Aside",
    }.get(state, state)


def _market_short(market_id: str) -> str:
    return {
        "NIFTY_INDEX": "Nifty",
        "BANKNIFTY_INDEX": "Bank Nifty",
        "SENSEX_INDEX": "Sensex",
    }.get(market_id, market_id)


# ─────────────────────────────────────────────────────────────────────────────
# Convenience: read store + analyze in one call (used by /signal endpoint)
# ─────────────────────────────────────────────────────────────────────────────

async def analyze_from_store(umsv_store) -> AlignmentResult:
    """Pull each market's current displayed state from the store and analyze."""
    per_market: dict[str, str] = {}
    for market_id in _ALL_MARKETS:
        try:
            umsv = await umsv_store.get(market_id)
            if umsv and umsv.get("signal_state"):
                per_market[market_id] = umsv["signal_state"]
        except Exception:
            pass
    return analyze(per_market)
