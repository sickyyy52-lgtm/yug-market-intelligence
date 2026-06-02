"""CP4: IV history (30-day samples + rank) and OI concentration tests."""
from __future__ import annotations

from datetime import date

import pytest

from services.yug_api.greeks import IVHistory, OITracker, compute_greeks_snapshot


# ── IV History ──────────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_iv_history_appends_and_caps_at_30(fake_redis):
    h = IVHistory(fake_redis)
    for i in range(45):
        await h.append_sample("NIFTY_INDEX", 12.0 + i * 0.1,
                              sample_date=date(2026, 4, 1) + _delta(i))
    samples = await h._read_list("NIFTY_INDEX")
    assert len(samples) == 30


@pytest.mark.asyncio
async def test_iv_history_deduplicates_same_date(fake_redis):
    h = IVHistory(fake_redis)
    await h.append_sample("NIFTY_INDEX", 12.0, sample_date=date(2026, 5, 18))
    await h.append_sample("NIFTY_INDEX", 14.0, sample_date=date(2026, 5, 18))
    samples = await h._read_list("NIFTY_INDEX")
    assert len(samples) == 1
    assert samples[0]["iv_pct"] == 14.0   # latest wins


@pytest.mark.asyncio
async def test_iv_rank_synthesizes_in_dev_mode(fake_redis):
    """First read in dev mode should synthesise a history so rank is meaningful."""
    h = IVHistory(fake_redis)
    rank = await h.get_rank("NIFTY_INDEX", 14.0)
    assert rank.samples_count == 30
    assert 0 <= rank.rank_percentile <= 100
    assert rank.source == "synthesized"


@pytest.mark.asyncio
async def test_iv_rank_label_responds_to_value(fake_redis):
    h = IVHistory(fake_redis)
    # Bootstrap history first
    await h.get_rank("NIFTY_INDEX", 14.0)

    # Now override today_iv to extremes
    low_rank = await h.get_rank("NIFTY_INDEX", 5.0)      # below floor
    high_rank = await h.get_rank("NIFTY_INDEX", 50.0)    # above ceiling
    assert low_rank.rank_percentile  == 0
    assert high_rank.rank_percentile == 100


@pytest.mark.asyncio
async def test_iv_ranks_differ_across_markets(fake_redis):
    """Synthesized history is seeded differently per market → ranges differ."""
    h = IVHistory(fake_redis)
    snap_n  = compute_greeks_snapshot("NIFTY_INDEX",     24850)
    snap_bn = compute_greeks_snapshot("BANKNIFTY_INDEX", 52340)
    rank_n  = await h.get_rank("NIFTY_INDEX",     snap_n.iv_used_pct)
    rank_bn = await h.get_rank("BANKNIFTY_INDEX", snap_bn.iv_used_pct)
    # Bank Nifty's typical IV (~18.5) > Nifty's (~14.2), so the absolute IV
    # range and today's reading will be different
    assert rank_n.max_30d_pct != rank_bn.max_30d_pct


# ── OI Tracker ─────────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_oi_snapshot_has_top_3_calls_and_puts(fake_redis):
    t = OITracker(fake_redis)
    snap = await t.read_today("NIFTY_INDEX", 24850.0)
    assert len(snap.top_calls) == 3
    assert len(snap.top_puts) == 3
    assert snap.pcr > 0


@pytest.mark.asyncio
async def test_oi_strikes_align_to_market_step(fake_redis):
    """NIFTY step=25, BANKNIFTY step=100, SENSEX step=100."""
    t = OITracker(fake_redis)

    nifty = await t.read_today("NIFTY_INDEX", 24850)
    bn    = await t.read_today("BANKNIFTY_INDEX", 52340)
    sx    = await t.read_today("SENSEX_INDEX", 81210)

    for r in nifty.top_calls + nifty.top_puts:
        assert r.strike % 25 == 0
    for r in bn.top_calls + bn.top_puts:
        assert r.strike % 100 == 0
    for r in sx.top_calls + sx.top_puts:
        assert r.strike % 100 == 0


@pytest.mark.asyncio
async def test_oi_top_strike_oi_is_largest_in_list(fake_redis):
    """Sanity check: by construction the closest-to-ATM strike should have the
    largest OI for either side (we model decay with distance)."""
    t = OITracker(fake_redis)
    snap = await t.read_today("NIFTY_INDEX", 24850)
    # top_calls are sorted by construction: ATM+step has the largest OI
    assert snap.top_calls[0].oi >= snap.top_calls[1].oi


@pytest.mark.asyncio
async def test_oi_day_shift_present(fake_redis):
    """Every OI row carries a day-over-day shift signed percentage."""
    t = OITracker(fake_redis)
    snap = await t.read_today("NIFTY_INDEX", 24850)
    for r in snap.top_calls + snap.top_puts:
        assert isinstance(r.day_shift_pct, float)
        # In synthesis the shift can be negative or positive but bounded
        assert -25 < r.day_shift_pct < 25


@pytest.mark.asyncio
async def test_pcr_in_reasonable_range(fake_redis):
    """Put/Call ratio should be between 0.3 and 3.0 in synthesis."""
    t = OITracker(fake_redis)
    snap = await t.read_today("NIFTY_INDEX", 24850)
    assert 0.3 < snap.pcr < 3.0


# ── helper ──────────────────────────────────────────────────────────────

def _delta(i: int):
    from datetime import timedelta
    return timedelta(days=i)
