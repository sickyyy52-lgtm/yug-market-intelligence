"""Market & Behavior Profile (MBP) — per-index identity registry.

Every characteristic that makes NIFTY, BANKNIFTY, and SENSEX *different*
lives here.  Engines, composers, planners, and the glossary all read from
this — never from generic constants.

If you add a new index later, add it here and the entire system adapts.

Refresh schedule: review baseline numbers (typical_iv, beta, daily move %)
each quarter against actual realized data.  Lot sizes change rarely but
SEBI does update them — check before each new financial year.
"""
from __future__ import annotations

import random
from dataclasses import dataclass, field
from typing import Any


# ─────────────────────────────────────────────────────────────────────────────
# Data models
# ─────────────────────────────────────────────────────────────────────────────

@dataclass(frozen=True)
class IntradayJourneyTemplate:
    """Per-market intraday narrative — captures microstructure differences.

    BANKNIFTY: first-hour leadership, choppier midday, sharper close.
    NIFTY:     smoother establishment, trend-followers, calmer overall.
    SENSEX:    BSE-clustered liquidity, lighter intraday range, often follows NIFTY.
    """
    morning: dict[str, str]   # signal_state → note
    midday:  dict[str, str]
    close:   dict[str, str]


@dataclass(frozen=True)
class MarketProfile:
    # ── Identity ──────────────────────────────────────────────────────────
    market_id:    str
    short_name:   str
    display_name: str
    exchange:     str   # "NSE" | "BSE"

    # ── Contract specs (SEBI-defined) ─────────────────────────────────────
    lot_size:    int
    strike_step: int
    tick_size:   float
    expiry_day:  str    # "Thursday" | "Friday"

    # ── Behavioural baseline (refresh quarterly) ──────────────────────────
    typical_daily_move_pct:    float   # avg absolute % move in a normal day
    typical_iv_pct:            float   # at-the-money IV in a normal regime
    realized_vol_30d_default:  float   # 30-day historical vol baseline
    beta_to_nifty:             float
    spot_baseline:             float   # used by dev seeder; replaced by live feed in prod

    # ── Microstructure context ────────────────────────────────────────────
    peak_liquidity_window: str        # human-readable
    top_constituents:      list[str]  # 3-5 names that drive the index
    primary_catalysts:     list[str]  # what moves this index most

    # ── Narrative pools ───────────────────────────────────────────────────
    # Each state has a list of why-bullets specific to *this* market.
    narrative_pool: dict[str, list[str]]

    # ── Intraday journey templates (used by Clarity) ──────────────────────
    journey_template: IntradayJourneyTemplate

    # ── Convenience methods ───────────────────────────────────────────────
    def comfort_range_for(self, spot: float) -> tuple[float, float]:
        """Return (low, high) — width scaled by this market's daily move."""
        width = spot * (self.typical_daily_move_pct / 100)
        return round(spot - width, 2), round(spot + width, 2)

    def lot_value(self, spot: float) -> float:
        """Notional rupee value of 1 lot at the given spot."""
        return spot * self.lot_size

    def lot_value_label(self, spot: float) -> str:
        v = self.lot_value(spot)
        if v >= 100_000:
            return f"≈ ₹{v / 100_000:.1f}L per lot"
        return f"≈ ₹{int(v):,} per lot"

    def pick_why_bullets(
        self,
        state: str,
        rng: random.Random,
        k: int = 3,
    ) -> list[str]:
        pool = self.narrative_pool.get(state, [])
        if not pool:
            return []
        return rng.sample(pool, k=min(k, len(pool)))

    def journey_note(self, state: str, window: str) -> str:
        tmpl = self.journey_template
        section = {
            "morning": tmpl.morning,
            "midday":  tmpl.midday,
            "close":   tmpl.close,
        }.get(window, {})
        return section.get(state, "")

    def beta_text(self, vol_label: str) -> str:
        """Glossary 'today_value' for Beta — different per market."""
        bv = self.beta_to_nifty
        # Beta is a market-vs-Nifty property; we modulate the verbal feel
        # by today's vol regime.
        if self.market_id == "NIFTY_INDEX":
            return f"≈ 1.00 (Nifty is the benchmark)"
        nuance = {
            "Calm":     "moving slightly less than usual",
            "Choppy":   "moving with typical sensitivity",
            "Unstable": "moving more than usual",
        }.get(vol_label, "moving with typical sensitivity")
        return f"≈ {bv:.2f} — {nuance}"

    def theta_text(self) -> str:
        """Glossary 'today_value' for Theta — different per market."""
        if self.market_id == "NIFTY_INDEX":
            return "₹8–12/day at-the-money"
        if self.market_id == "BANKNIFTY_INDEX":
            return "₹30–55/day at-the-money"
        if self.market_id == "SENSEX_INDEX":
            return "₹15–25/day at-the-money"
        return "₹10–15/day at-the-money"

    def iv_rank_text(self, vol_label: str) -> str:
        """IV percentile vs this market's own 30-day baseline."""
        baseline = self.typical_iv_pct
        rank = {
            "Calm":     30,
            "Choppy":   55,
            "Unstable": 78,
        }.get(vol_label, 45)
        return f"IV ≈ {baseline:.1f}%, rank ≈ {rank}%"

    def volume_text(self, state: str) -> str:
        """Per-market volume description."""
        if self.market_id == "BANKNIFTY_INDEX":
            return {
                "BULLISH":     "Heavy — bank buying conviction",
                "BEARISH":     "Very heavy — banks under pressure",
                "NEUTRAL":     "Average — financials quiet",
                "STAND_ASIDE": "Mixed — rate cycle in flux",
            }.get(state, "Average")
        if self.market_id == "SENSEX_INDEX":
            return {
                "BULLISH":     "Healthy — Reliance + HDFC supporting",
                "BEARISH":     "Heavy — index heavyweights selling",
                "NEUTRAL":     "Below average — narrow-base activity",
                "STAND_ASIDE": "Mixed — large constituents disagreeing",
            }.get(state, "Average")
        return {
            "BULLISH":     "Healthy — broad-based buying",
            "BEARISH":     "Heavy — selling conviction across sectors",
            "NEUTRAL":     "Below average — quiet day",
            "STAND_ASIDE": "Mixed — institutional players absent",
        }.get(state, "Average")


# ─────────────────────────────────────────────────────────────────────────────
# The three V1 profiles
# ─────────────────────────────────────────────────────────────────────────────

NIFTY = MarketProfile(
    market_id="NIFTY_INDEX",
    short_name="NIFTY",
    display_name="Nifty 50",
    exchange="NSE",

    lot_size=50,
    strike_step=25,
    tick_size=0.05,
    expiry_day="Thursday",

    typical_daily_move_pct=0.62,
    typical_iv_pct=14.2,
    realized_vol_30d_default=12.4,
    beta_to_nifty=1.00,
    spot_baseline=24850.0,

    peak_liquidity_window="All day, peaks 9:30–10:00 and 14:30–15:15 IST",
    top_constituents=["HDFC Bank", "Reliance", "ICICI Bank", "Infosys", "TCS"],
    primary_catalysts=[
        "FII/DII flows",
        "Global cues (S&P, Nasdaq, Asian indices)",
        "IT-cos earnings + INR/USD",
        "Banking sector news (overlap with BANKNIFTY)",
    ],

    narrative_pool={
        "BULLISH": [
            "FII flows turning supportive — broad-based buying.",
            "IT and financial weights moving together — index lift.",
            "GEX walls sit above current price; dealers passive.",
            "Cross-market: Nifty leading both Bank Nifty and Sensex.",
            "Volatility is calm; calls reasonably priced.",
            "Global cues constructive; gap-up holds well.",
        ],
        "BEARISH": [
            "FII selling pressure; rolls shifting lower.",
            "IT-cos weak on INR strength — broader index drags.",
            "Heavy put OI building near current strikes.",
            "Volatility rising; insurance being bought.",
            "Global risk-off — Asia and US futures pointing down.",
            "Banking sector weakness compounding the move.",
        ],
        "NEUTRAL": [
            "Range-bound positioning — no strong sector lean.",
            "OI balanced around spot; both sides matched.",
            "FII activity muted ahead of upcoming events.",
            "Sector rotation without a directional pull.",
            "Volatility soft; options pricing a quiet day.",
            "Yesterday's range likely holds.",
        ],
        "STAND_ASIDE": [
            "Conflicting signals across engines — no clear read.",
            "Volatility unstable; options moving more than the index.",
            "FII vs DII flows opposing — institutional indecision.",
            "Major event ahead (Fed/RBI/budget) — wait for it.",
        ],
    },

    journey_template=IntradayJourneyTemplate(
        morning={
            "BULLISH":     "Constructive open. First-hour holds usually establish the day.",
            "BEARISH":     "Cautious open. Bounces tend to fade early — sellers patient.",
            "NEUTRAL":     "Opens near pivot. Expect chop until 11 AM gives direction.",
            "STAND_ASIDE": "Conflicting global cues at the open. Wait 90 minutes.",
        },
        midday={
            "BULLISH":     "Calm grind higher. Nifty rarely breaks trend in the midday lull.",
            "BEARISH":     "Steady drift lower if banks confirm.",
            "NEUTRAL":     "Tight range. Volume thins — wait for the close hour.",
            "STAND_ASIDE": "Volatility unsteady. Patience now is alpha.",
        },
        close={
            "BULLISH":     "Final hour tends to lock the gain — closes near upper edge.",
            "BEARISH":     "Closes near day's low — sellers don't let up.",
            "NEUTRAL":     "Close near mid-range. Yesterday's high/low both respected.",
            "STAND_ASIDE": "Late-day moves often false. Don't chase.",
        },
    ),
)


BANKNIFTY = MarketProfile(
    market_id="BANKNIFTY_INDEX",
    short_name="BANKNIFTY",
    display_name="Bank Nifty",
    exchange="NSE",

    lot_size=15,
    strike_step=100,
    tick_size=0.05,
    expiry_day="Thursday",

    typical_daily_move_pct=0.90,
    typical_iv_pct=18.5,
    realized_vol_30d_default=16.8,
    beta_to_nifty=1.45,
    spot_baseline=52340.0,

    peak_liquidity_window="Heaviest 9:30–10:30 IST; final hour second peak",
    top_constituents=["HDFC Bank", "ICICI Bank", "SBI", "Kotak Bank", "Axis Bank"],
    primary_catalysts=[
        "RBI policy + interest rate decisions",
        "NPA/asset quality cycles",
        "Bank earnings (quarterly waves)",
        "Credit growth + deposit data",
        "Inflation prints (rate trajectory)",
    ],

    narrative_pool={
        "BULLISH": [
            "Private banks leading — HDFC Bank + ICICI buying conviction.",
            "Credit-growth outlook supportive; rates expected steady.",
            "OI shifting up — rolls bullish.",
            "Sector flow positive; PSU banks confirming the move.",
            "Banking-sector volatility cooling — comfortable buy zone.",
            "Cross-market: Bank Nifty leading Nifty for direction.",
        ],
        "BEARISH": [
            "Asset-quality fears resurfacing — PSU banks under pressure.",
            "Rate-hike risk; financials reprice down.",
            "Heavy put OI at near-money strikes — dealers defensive.",
            "FII selling concentrated in financials.",
            "HDFC Bank weakness dragging the index.",
            "Bank Nifty leading lower; Nifty follows half a step behind.",
        ],
        "NEUTRAL": [
            "Range-bound ahead of RBI commentary.",
            "Mixed bank earnings — winners and losers balanced.",
            "Sector flow flat; no PSU/private rotation today.",
            "Volatility moderate; rangebound options selling possible.",
            "Bank Nifty in chop — typical post-event consolidation.",
        ],
        "STAND_ASIDE": [
            "RBI policy window — Yug stays out near event.",
            "Volatility expanding ahead of a known catalyst.",
            "Sector signals conflicting — wait for credit data.",
            "Bank Nifty often whipsaws around expiry; pick your spot tomorrow.",
        ],
    },

    journey_template=IntradayJourneyTemplate(
        morning={
            "BULLISH":     "Bank Nifty often sets the day's direction in the first 60 min. Watch 9:30–10:30.",
            "BEARISH":     "Aggressive selling in financials usually shows up before 10 AM.",
            "NEUTRAL":     "First hour can be choppy; direction often clarifies after 10:30.",
            "STAND_ASIDE": "Bank Nifty whipsaws hardest in the first hour — sit it out.",
        },
        midday={
            "BULLISH":     "Holds the morning gain; private banks defending the move.",
            "BEARISH":     "Choppy fade — PSU banks accelerating the down move.",
            "NEUTRAL":     "Tight midday range. Liquidity thins until 14:30.",
            "STAND_ASIDE": "Unstable midday — wide premium swings, low volume.",
        },
        close={
            "BULLISH":     "Final hour often sees a sharp re-rate up. Watch HDFCB closing print.",
            "BEARISH":     "Closes near low; expiry-week pressure intensifies.",
            "NEUTRAL":     "Close range-bound but premiums expand into close.",
            "STAND_ASIDE": "Last-hour moves often reverse next morning. Don't chase.",
        },
    ),
)


SENSEX = MarketProfile(
    market_id="SENSEX_INDEX",
    short_name="SENSEX",
    display_name="Sensex",
    exchange="BSE",

    lot_size=10,
    strike_step=100,
    tick_size=0.05,
    expiry_day="Friday",

    typical_daily_move_pct=0.58,
    typical_iv_pct=13.5,
    realized_vol_30d_default=12.1,
    beta_to_nifty=0.95,
    spot_baseline=81210.0,

    peak_liquidity_window="BSE-clustered; lighter overall vs NIFTY/BANKNIFTY",
    top_constituents=["Reliance", "HDFC Bank", "Infosys", "ICICI Bank", "TCS"],
    primary_catalysts=[
        "Reliance-specific news (heavy index weight)",
        "HDFC Bank earnings + commentary",
        "BSE-listed large-cap moves",
        "Global cues (similar to NIFTY)",
    ],

    narrative_pool={
        "BULLISH": [
            "Reliance lifting — single-stock weight matters here.",
            "HDFC Bank + ICICI confirming; financial heavyweights aligned.",
            "BSE auction showing strong opening interest.",
            "Sensex tracking Nifty closely; cross-market alignment.",
            "Volatility soft on BSE side; range plays comfortable.",
        ],
        "BEARISH": [
            "Reliance weakness — outsized index drag.",
            "HDFC Bank under pressure pulling Sensex down.",
            "FII selling concentrated in BSE heavyweights.",
            "Sensex leading Nifty lower on stock-specific weakness.",
            "Volatility rising on BSE; insurance being bid.",
        ],
        "NEUTRAL": [
            "Sensex narrow-range — top constituents balanced.",
            "Reliance flat; no single name driving the index.",
            "BSE volumes light — quiet day across the board.",
            "Tracking Nifty without strong divergence.",
        ],
        "STAND_ASIDE": [
            "Sensex tighter than Nifty today — wait for direction.",
            "Single-stock dominance creates unpredictability.",
            "BSE expiry week — premium decay erratic.",
        ],
    },

    journey_template=IntradayJourneyTemplate(
        morning={
            "BULLISH":     "Sensex tracks Nifty's lead. Watch HDFC Bank + Reliance opening prints.",
            "BEARISH":     "Heavyweight selling typically shows in pre-open. Quiet bounces.",
            "NEUTRAL":     "Sensex tends to be tighter than Nifty in the morning. Range-bound.",
            "STAND_ASIDE": "BSE often has lower clarity early. Let it develop.",
        },
        midday={
            "BULLISH":     "Holds the gain; less volatile midday than Nifty.",
            "BEARISH":     "Slow grind lower; rarely sharp midday breakdowns.",
            "NEUTRAL":     "Very tight range; BSE thin volumes amplify mid-day quiet.",
            "STAND_ASIDE": "Midday choppy on BSE — expect mean-reversion to morning levels.",
        },
        close={
            "BULLISH":     "Closes near upper edge; less momentum than BankNifty.",
            "BEARISH":     "Closes near lows; Reliance/HDFCB closing prints matter most.",
            "NEUTRAL":     "Close near mid-range. BSE expiry effects show up on Fridays.",
            "STAND_ASIDE": "Wait for tomorrow's pre-open auction to clarify.",
        },
    ),
)


# ─────────────────────────────────────────────────────────────────────────────
# Registry — public API
# ─────────────────────────────────────────────────────────────────────────────

_REGISTRY: dict[str, MarketProfile] = {
    "NIFTY_INDEX":     NIFTY,
    "BANKNIFTY_INDEX": BANKNIFTY,
    "SENSEX_INDEX":    SENSEX,
}


def get_profile(market_id: str) -> MarketProfile:
    """Return the MBP for a market.  Raises KeyError on unknown markets —
    we want that to be loud, not silent."""
    if market_id not in _REGISTRY:
        raise KeyError(
            f"No MarketProfile for {market_id!r}. "
            f"Known markets: {sorted(_REGISTRY)}"
        )
    return _REGISTRY[market_id]


def all_market_ids() -> list[str]:
    return list(_REGISTRY.keys())


def all_profiles() -> dict[str, MarketProfile]:
    return dict(_REGISTRY)
