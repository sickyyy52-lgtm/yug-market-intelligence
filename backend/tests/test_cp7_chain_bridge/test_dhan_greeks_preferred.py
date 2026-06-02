"""Bridge must prefer Dhan's pre-computed Greeks over local Black-Scholes
when Dhan provides them — and fall back to BS only when Dhan returns null."""
from __future__ import annotations

import pytest

from services.yug_api.chain_bridge import apply_chain_to_buffer, _pick_greeks
from services.igrix_ingestor.chain_buffer import get_buffer


def test_pick_greeks_prefers_dhan_when_all_three_present():
    row = {
        "call_delta": 0.42, "call_gamma": 0.00012, "call_theta": -8.7,
    }
    g = _pick_greeks(row, "call", spot=24800, strike=24850,
                     iv_pct=14.0, t_years=0.01)
    assert g["delta"] == 0.42
    assert g["gamma"] == 0.00012
    assert g["theta"] == -8.7


def test_pick_greeks_falls_back_to_bs_when_dhan_missing():
    row = {"call_delta": None, "call_gamma": None, "call_theta": None}
    g = _pick_greeks(row, "call", spot=24800, strike=24800,
                     iv_pct=14.0, t_years=0.01)
    # BS-computed ATM call delta should be near 0.5
    assert 0.4 < g["delta"] < 0.6


def test_pick_greeks_falls_back_when_any_field_missing():
    """All three must be present to use Dhan; otherwise BS for consistency."""
    row = {"call_delta": 0.42, "call_gamma": 0.0001, "call_theta": None}
    g = _pick_greeks(row, "call", spot=24800, strike=24800,
                     iv_pct=14.0, t_years=0.01)
    # Used BS, so delta won't be 0.42
    assert g["delta"] != 0.42


def test_bridge_uses_dhan_greeks_when_chain_contains_them(monkeypatch):
    """End-to-end: chain rows with Dhan Greeks → leg gets Dhan values."""
    from services.igrix_ingestor import chain_buffer as cb_mod
    monkeypatch.setattr(cb_mod, "_buffers", {})

    rows = [{
        "strike": 24800.0,
        "call_ltp": 145.0, "put_ltp": 35.0,
        "call_oi": 12500, "put_oi": 18000,
        "call_iv": 14.0, "put_iv": 14.2,
        # Dhan-provided Greeks
        "call_delta": 0.52, "call_gamma": 0.00018,
        "call_theta": -9.5, "call_vega": 12.1,
        "put_delta": -0.48, "put_gamma": 0.00018,
        "put_theta": -8.8, "put_vega": 12.1,
        "call_bid": 144.8, "call_ask": 145.2,
        "put_bid": 34.8, "put_ask": 35.2,
        "call_volume": 1500, "put_volume": 2200,
    }]
    apply_chain_to_buffer(
        "NIFTY_INDEX", spot=24800, futures_near=24800,
        rows=rows, days_to_expiry=3,
    )
    leg = get_buffer("NIFTY_INDEX")._legs[24800.0]
    # Dhan's delta wins, not BS-computed
    assert leg.delta_call == 0.52
    assert leg.delta_put  == -0.48
    assert leg.gamma_call == 0.00018
    # Bid/ask from Dhan, not synthesized
    assert leg.bid_call == 144.8
    assert leg.ask_call == 145.2
    # Volume preserved
    assert leg.volume_call == 1500


def test_bridge_synthesises_only_when_dhan_omits_greeks(monkeypatch):
    from services.igrix_ingestor import chain_buffer as cb_mod
    monkeypatch.setattr(cb_mod, "_buffers", {})

    rows = [{
        "strike": 24800.0,
        "call_ltp": 145.0, "put_ltp": 35.0,
        "call_oi": 12500, "put_oi": 18000,
        "call_iv": 14.0, "put_iv": 14.2,
        # Greeks intentionally omitted (None)
    }]
    apply_chain_to_buffer(
        "NIFTY_INDEX", spot=24800, futures_near=24800,
        rows=rows, days_to_expiry=3,
    )
    leg = get_buffer("NIFTY_INDEX")._legs[24800.0]
    # BS-computed ATM call delta should be near 0.5
    assert 0.4 < leg.delta_call < 0.6
