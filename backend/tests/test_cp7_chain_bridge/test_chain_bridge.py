"""CP7 — Chain bridge tests: Dhan REST chain → ChainBuffer → engine cycle."""
from __future__ import annotations

import pytest

from services.yug_api.chain_bridge import apply_chain_to_buffer
from services.igrix_ingestor.chain_buffer import ChainBuffer, get_buffer


# Sample chain shape produced by dhan_chain_cache._flatten_chain
_SAMPLE_NIFTY_ROWS = [
    {"strike": 24700.0, "call_ltp": 220.0, "put_ltp": 15.0,
     "call_oi": 8000, "put_oi": 25000, "call_iv": 13.5, "put_iv": 13.8},
    {"strike": 24800.0, "call_ltp": 145.0, "put_ltp": 35.0,
     "call_oi": 12500, "put_oi": 18000, "call_iv": 13.8, "put_iv": 14.0},
    {"strike": 24850.0, "call_ltp": 105.0, "put_ltp": 55.0,
     "call_oi": 9000, "put_oi": 15500, "call_iv": 13.9, "put_iv": 14.1},
    {"strike": 24900.0, "call_ltp": 70.0,  "put_ltp": 90.0,
     "call_oi": 11000, "put_oi": 12000, "call_iv": 14.0, "put_iv": 14.2},
    {"strike": 25000.0, "call_ltp": 25.0,  "put_ltp": 200.0,
     "call_oi": 22000, "put_oi": 7500,  "call_iv": 14.3, "put_iv": 14.5},
]


# ── Core: bridge populates ChainBuffer correctly ─────────────────────────────

def test_apply_populates_legs_dict(monkeypatch):
    # Reset the registry so test buffers don't bleed
    from services.igrix_ingestor import chain_buffer as cb_mod
    monkeypatch.setattr(cb_mod, "_buffers", {})

    ok = apply_chain_to_buffer(
        "NIFTY_INDEX", spot=24850.0, futures_near=24860.0,
        rows=_SAMPLE_NIFTY_ROWS, days_to_expiry=3,
    )
    assert ok is True

    buf = get_buffer("NIFTY_INDEX")
    assert buf._spot == 24850.0
    assert buf._futures_near == 24860.0
    assert len(buf._legs) == 5
    assert 24800.0 in buf._legs


def test_buffer_has_data_returns_true_after_bridge(monkeypatch):
    from services.igrix_ingestor import chain_buffer as cb_mod
    monkeypatch.setattr(cb_mod, "_buffers", {})
    apply_chain_to_buffer(
        "NIFTY_INDEX", spot=24800, futures_near=24800,
        rows=_SAMPLE_NIFTY_ROWS, days_to_expiry=2,
    )
    assert get_buffer("NIFTY_INDEX").has_data() is True


def test_snapshot_is_engine_ready(monkeypatch):
    from services.igrix_ingestor import chain_buffer as cb_mod
    monkeypatch.setattr(cb_mod, "_buffers", {})
    apply_chain_to_buffer(
        "NIFTY_INDEX", spot=24800, futures_near=24800,
        rows=_SAMPLE_NIFTY_ROWS, days_to_expiry=2,
    )
    snap = get_buffer("NIFTY_INDEX").snapshot()
    assert snap is not None
    assert snap.market_id == "NIFTY_INDEX"
    assert snap.spot == 24800
    assert len(snap.legs) == 5
    # Each leg has plausible Greeks
    atm = snap.legs[24800.0]
    assert 0.0 <= atm.gamma_call <= 0.01
    assert 0.3 < atm.delta_call < 0.7    # ATM delta near 0.5
    assert -0.7 < atm.delta_put < -0.3
    # Premium/OI fields preserved from input
    assert atm.ltp_call == 145.0
    assert atm.oi_put == 18000


def test_iv_stored_as_fraction(monkeypatch):
    """Engines expect IV as a fraction (0.14), not a percent (14.0)."""
    from services.igrix_ingestor import chain_buffer as cb_mod
    monkeypatch.setattr(cb_mod, "_buffers", {})
    apply_chain_to_buffer(
        "NIFTY_INDEX", spot=24800, futures_near=24800,
        rows=_SAMPLE_NIFTY_ROWS, days_to_expiry=2,
    )
    leg = get_buffer("NIFTY_INDEX")._legs[24800.0]
    assert 0.05 < leg.iv_call < 0.5
    assert 0.05 < leg.iv_put < 0.5


# ── Failure modes (must be silent + no-op) ───────────────────────────────────

def test_apply_returns_false_on_empty_rows(monkeypatch):
    from services.igrix_ingestor import chain_buffer as cb_mod
    monkeypatch.setattr(cb_mod, "_buffers", {})
    ok = apply_chain_to_buffer(
        "NIFTY_INDEX", spot=24800, futures_near=24800,
        rows=[], days_to_expiry=2,
    )
    assert ok is False
    assert get_buffer("NIFTY_INDEX").has_data() is False


def test_apply_returns_false_on_zero_spot(monkeypatch):
    from services.igrix_ingestor import chain_buffer as cb_mod
    monkeypatch.setattr(cb_mod, "_buffers", {})
    ok = apply_chain_to_buffer(
        "NIFTY_INDEX", spot=0, futures_near=0,
        rows=_SAMPLE_NIFTY_ROWS, days_to_expiry=2,
    )
    assert ok is False


def test_apply_skips_bad_strikes(monkeypatch):
    from services.igrix_ingestor import chain_buffer as cb_mod
    monkeypatch.setattr(cb_mod, "_buffers", {})
    rows = [
        {"strike": "not-a-number", "call_ltp": 100, "put_ltp": 50,
         "call_oi": 1000, "put_oi": 1000, "call_iv": 14, "put_iv": 14},
        {"strike": -50.0, "call_ltp": 100, "put_ltp": 50,
         "call_oi": 1000, "put_oi": 1000, "call_iv": 14, "put_iv": 14},
        {"strike": 24800.0, "call_ltp": 145, "put_ltp": 35,
         "call_oi": 12500, "put_oi": 18000, "call_iv": 14, "put_iv": 14},
    ]
    ok = apply_chain_to_buffer(
        "NIFTY_INDEX", spot=24800, futures_near=24800,
        rows=rows, days_to_expiry=2,
    )
    assert ok is True
    legs = get_buffer("NIFTY_INDEX")._legs
    assert len(legs) == 1
    assert 24800.0 in legs


def test_default_iv_used_when_missing(monkeypatch):
    from services.igrix_ingestor import chain_buffer as cb_mod
    monkeypatch.setattr(cb_mod, "_buffers", {})
    rows = [{"strike": 24800.0, "call_ltp": 145, "put_ltp": 35,
             "call_oi": 12500, "put_oi": 18000}]  # no IV fields
    apply_chain_to_buffer(
        "NIFTY_INDEX", spot=24800, futures_near=24800,
        rows=rows, days_to_expiry=2,
    )
    leg = get_buffer("NIFTY_INDEX")._legs[24800.0]
    # Should fall back to _DEFAULT_IV_PCT (14%) → 0.14
    assert leg.iv_call == pytest.approx(0.14, rel=0.01)


# ── Continuity: prev_* fields preserved across refreshes ─────────────────────

def test_prev_oi_preserved_across_refreshes(monkeypatch):
    """ECF and MSE engines need previous-tick OI for velocity computation."""
    from services.igrix_ingestor import chain_buffer as cb_mod
    monkeypatch.setattr(cb_mod, "_buffers", {})

    apply_chain_to_buffer(
        "NIFTY_INDEX", spot=24800, futures_near=24800,
        rows=_SAMPLE_NIFTY_ROWS, days_to_expiry=2,
    )
    # Bump OI on the 24800 strike
    bumped = [dict(r) for r in _SAMPLE_NIFTY_ROWS]
    for r in bumped:
        if r["strike"] == 24800.0:
            r["call_oi"] = 15000
            r["put_oi"] = 20000

    apply_chain_to_buffer(
        "NIFTY_INDEX", spot=24800, futures_near=24800,
        rows=bumped, days_to_expiry=2,
    )

    leg = get_buffer("NIFTY_INDEX")._legs[24800.0]
    assert leg.oi_call == 15000
    assert leg.prev_oi_call == 12500       # original value preserved
    assert leg.oi_put == 20000
    assert leg.prev_oi_put == 18000


# ── Engine pipeline integration smoke ────────────────────────────────────────

def test_engine_pipeline_runs_on_bridged_chain(monkeypatch):
    """End-to-end: bridge a chain → engine pipeline produces UMSV without error."""
    from services.igrix_ingestor import chain_buffer as cb_mod
    monkeypatch.setattr(cb_mod, "_buffers", {})
    apply_chain_to_buffer(
        "NIFTY_INDEX", spot=24800, futures_near=24800,
        rows=_SAMPLE_NIFTY_ROWS, days_to_expiry=2,
    )
    snap = get_buffer("NIFTY_INDEX").snapshot()
    assert snap is not None

    from services.igrix_engines.pipeline import get_pipeline
    pipeline = get_pipeline("NIFTY_INDEX")
    umsv = pipeline.run(snap)
    assert isinstance(umsv, dict)
    assert "signal_state" in umsv
    assert umsv["signal_state"] in {"BULLISH", "BEARISH", "NEUTRAL", "STAND_ASIDE"}
