"""CP2: MarketProfile registry shape + completeness tests.

These verify that every market has the 12+ required identity fields and that
the helpers produce per-market-distinct outputs.
"""
from __future__ import annotations

import pytest

from services.yug_api.mbp_registry import (
    BANKNIFTY, NIFTY, SENSEX,
    all_market_ids, all_profiles, get_profile,
)


# ── Registry shape ──────────────────────────────────────────────────────────

def test_registry_has_three_markets():
    assert set(all_market_ids()) == {"NIFTY_INDEX", "BANKNIFTY_INDEX", "SENSEX_INDEX"}


def test_get_profile_returns_correct_object():
    assert get_profile("NIFTY_INDEX") is NIFTY
    assert get_profile("BANKNIFTY_INDEX") is BANKNIFTY
    assert get_profile("SENSEX_INDEX") is SENSEX


def test_get_profile_raises_on_unknown():
    with pytest.raises(KeyError):
        get_profile("UNKNOWN_INDEX")


# ── Required-field completeness ─────────────────────────────────────────────

REQUIRED_FIELDS = [
    "market_id", "short_name", "display_name", "exchange",
    "lot_size", "strike_step", "tick_size", "expiry_day",
    "typical_daily_move_pct", "typical_iv_pct",
    "realized_vol_30d_default", "beta_to_nifty", "spot_baseline",
    "peak_liquidity_window", "top_constituents", "primary_catalysts",
    "narrative_pool", "journey_template",
]


@pytest.mark.parametrize("profile", [NIFTY, BANKNIFTY, SENSEX])
def test_every_profile_has_all_required_fields(profile):
    for field in REQUIRED_FIELDS:
        assert hasattr(profile, field), f"{profile.market_id} missing {field}"


# ── Per-market values must actually differ ──────────────────────────────────

def test_lot_sizes_differ_across_markets():
    sizes = {p.lot_size for p in all_profiles().values()}
    assert len(sizes) == 3   # all three distinct


def test_strike_steps_match_reality():
    assert NIFTY.strike_step == 25
    assert BANKNIFTY.strike_step == 100
    assert SENSEX.strike_step == 100


def test_betas_are_distinct():
    betas = {p.beta_to_nifty for p in all_profiles().values()}
    assert len(betas) == 3
    # Sanity: NIFTY is exactly 1.0
    assert NIFTY.beta_to_nifty == 1.0
    # BankNifty more reactive than Sensex
    assert BANKNIFTY.beta_to_nifty > SENSEX.beta_to_nifty


def test_typical_iv_differs_by_market():
    ivs = {p.typical_iv_pct for p in all_profiles().values()}
    assert len(ivs) == 3
    # BankNifty has the highest baseline IV
    assert BANKNIFTY.typical_iv_pct == max(ivs)


def test_exchange_assignments_correct():
    assert NIFTY.exchange == "NSE"
    assert BANKNIFTY.exchange == "NSE"
    assert SENSEX.exchange == "BSE"


def test_expiry_days_correct():
    assert NIFTY.expiry_day == "Thursday"
    assert BANKNIFTY.expiry_day == "Thursday"
    assert SENSEX.expiry_day == "Friday"


# ── Comfort range differs by market ─────────────────────────────────────────

def test_comfort_range_widths_differ():
    """For the same notional spot, each market's comfort range width should differ."""
    spot = 50_000
    nifty_low, nifty_high = NIFTY.comfort_range_for(spot)
    bn_low, bn_high = BANKNIFTY.comfort_range_for(spot)
    sx_low, sx_high = SENSEX.comfort_range_for(spot)

    nifty_width = nifty_high - nifty_low
    bn_width = bn_high - bn_low
    sx_width = sx_high - sx_low

    # All three should be different
    assert nifty_width != bn_width
    assert bn_width != sx_width
    assert sx_width != nifty_width
    # BankNifty has the widest (highest daily move %)
    assert bn_width > nifty_width
    assert bn_width > sx_width


# ── Lot value labels (per-market sizing UX) ────────────────────────────────

def test_lot_value_label_at_baseline_spot():
    nifty_label = NIFTY.lot_value_label(NIFTY.spot_baseline)
    bn_label    = BANKNIFTY.lot_value_label(BANKNIFTY.spot_baseline)
    sx_label    = SENSEX.lot_value_label(SENSEX.spot_baseline)

    # All non-empty and contain ₹
    for label in (nifty_label, bn_label, sx_label):
        assert label
        assert "₹" in label

    # Labels should differ — different lot × different price
    assert len({nifty_label, bn_label, sx_label}) == 3


def test_lot_value_uses_correct_lot_size():
    spot = 24_000
    expected_nifty = spot * 50    # NIFTY lot = 50
    expected_bn    = spot * 15    # BankNifty lot = 15
    expected_sx    = spot * 10    # Sensex lot = 10
    assert NIFTY.lot_value(spot) == expected_nifty
    assert BANKNIFTY.lot_value(spot) == expected_bn
    assert SENSEX.lot_value(spot) == expected_sx


# ── Narrative pool — different content per market ───────────────────────────

def test_narrative_pools_cover_all_4_states():
    for profile in (NIFTY, BANKNIFTY, SENSEX):
        for state in ("BULLISH", "BEARISH", "NEUTRAL", "STAND_ASIDE"):
            assert profile.narrative_pool.get(state), \
                f"{profile.market_id} missing pool for {state}"


def test_banknifty_bullets_mention_banks_or_rbi():
    """The BANKNIFTY narrative pool should be visibly banking-specific."""
    flat_text = " ".join(
        bullet
        for bullets in BANKNIFTY.narrative_pool.values()
        for bullet in bullets
    ).lower()
    # Must mention at least one banking-specific noun
    banking_keywords = ["bank", "rbi", "credit", "rate", "financ", "hdfc", "icici", "psu"]
    hits = [k for k in banking_keywords if k in flat_text]
    assert len(hits) >= 4, f"BANKNIFTY pool feels generic — hits: {hits}"


def test_nifty_bullets_mention_fii_or_it_cos():
    flat_text = " ".join(
        bullet
        for bullets in NIFTY.narrative_pool.values()
        for bullet in bullets
    ).lower()
    keywords = ["fii", "dii", "it", "infra", "global"]
    hits = [k for k in keywords if k in flat_text]
    assert len(hits) >= 2, f"NIFTY pool isn't NIFTY-specific — hits: {hits}"


def test_sensex_bullets_mention_reliance_or_hdfc():
    flat_text = " ".join(
        bullet
        for bullets in SENSEX.narrative_pool.values()
        for bullet in bullets
    ).lower()
    keywords = ["reliance", "hdfc", "bse"]
    hits = [k for k in keywords if k in flat_text]
    assert len(hits) >= 2, f"SENSEX pool not SENSEX-specific — hits: {hits}"


def test_narrative_pools_dont_share_content_across_markets():
    """No bullet should appear verbatim in two different markets' pools."""
    profiles = [NIFTY, BANKNIFTY, SENSEX]
    all_bullets = []
    for p in profiles:
        for bullets in p.narrative_pool.values():
            all_bullets.extend(bullets)
    # All bullets unique
    assert len(all_bullets) == len(set(all_bullets)), \
        "Some bullets appear in multiple narrative pools (markets should differ)"


# ── Journey templates differ per market ────────────────────────────────────

def test_journey_morning_notes_differ_per_market():
    for state in ("BULLISH", "BEARISH", "NEUTRAL", "STAND_ASIDE"):
        notes = {
            NIFTY.journey_note(state, "morning"),
            BANKNIFTY.journey_note(state, "morning"),
            SENSEX.journey_note(state, "morning"),
        }
        # All three morning notes for a given state must differ
        assert len(notes) == 3, f"State={state}: morning notes overlap"


def test_banknifty_journey_mentions_first_hour():
    """BankNifty's morning notes should reference the first-hour leadership trait."""
    notes = " ".join(BANKNIFTY.journey_template.morning.values()).lower()
    assert "first" in notes or "9:30" in notes or "10" in notes


# ── Per-market glossary text helpers ────────────────────────────────────────

def test_beta_text_distinct_per_market():
    texts = {
        NIFTY.beta_text("Calm"),
        BANKNIFTY.beta_text("Calm"),
        SENSEX.beta_text("Calm"),
    }
    assert len(texts) == 3


def test_theta_text_distinct_per_market():
    texts = {NIFTY.theta_text(), BANKNIFTY.theta_text(), SENSEX.theta_text()}
    assert len(texts) == 3
    # BANKNIFTY theta should be the largest range (highest premiums)
    assert "55" in BANKNIFTY.theta_text() or "50" in BANKNIFTY.theta_text()


def test_iv_rank_text_uses_market_baseline():
    nifty_iv_text = NIFTY.iv_rank_text("Calm")
    bn_iv_text    = BANKNIFTY.iv_rank_text("Calm")
    assert f"{NIFTY.typical_iv_pct:.1f}" in nifty_iv_text
    assert f"{BANKNIFTY.typical_iv_pct:.1f}" in bn_iv_text


def test_volume_text_per_market_distinct():
    """BANKNIFTY and SENSEX should have visibly different volume language."""
    for state in ("BULLISH", "BEARISH", "NEUTRAL", "STAND_ASIDE"):
        texts = {
            NIFTY.volume_text(state),
            BANKNIFTY.volume_text(state),
            SENSEX.volume_text(state),
        }
        # All three should be different texts
        assert len(texts) == 3, f"Volume text not distinct for state={state}"
