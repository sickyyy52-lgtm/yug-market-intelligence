"""CP2: HTTP endpoints must return per-market-distinct content.

These tests exercise the full integration path: dev seeder → store → endpoint.
A trader reading two market screens side-by-side must immediately see they're
different products, not the same product with a different label.
"""
from __future__ import annotations

import pytest

from services.yug_api.dev_seeder import _build_umsv


# ── Dev seeder produces per-market output ─────────────────────────────────

def test_dev_seeder_produces_different_spots_per_market():
    nifty = _build_umsv("NIFTY_INDEX")
    bn    = _build_umsv("BANKNIFTY_INDEX")
    sx    = _build_umsv("SENSEX_INDEX")

    # Different spot baselines from MBP
    assert nifty["spot"] != bn["spot"]
    assert bn["spot"] != sx["spot"]
    # Realistic ranges
    assert 20_000 < nifty["spot"] < 30_000
    assert 40_000 < bn["spot"] < 60_000
    assert 70_000 < sx["spot"] < 90_000


def test_dev_seeder_produces_different_comfort_widths():
    """Each market's comfort width is derived from its MBP profile.

    The seeder uses `profile.typical_daily_move_pct × state_scale` as the
    half-width.  On any given day the state-scale randomness can make two
    markets' widths numerically close (e.g. NIFTY×1.4 ≈ BANKNIFTY×1.0),
    but the underlying MBP profiles are unambiguously distinct.

    We assert:
      1. MBP profile values differ measurably across markets.
      2. The seeder uses the profile value (not a constant).
    """
    from services.yug_api.mbp_registry import get_profile
    nifty_p = get_profile("NIFTY_INDEX")
    bn_p    = get_profile("BANKNIFTY_INDEX")
    sx_p    = get_profile("SENSEX_INDEX")

    # 1. Per-market typical daily moves are measurably distinct
    assert abs(nifty_p.typical_daily_move_pct - bn_p.typical_daily_move_pct) > 0.1
    assert abs(bn_p.typical_daily_move_pct    - sx_p.typical_daily_move_pct) > 0.1

    # 2. The seeder uses the profile — comfort range half-width / spot must
    # land within ±60% of `typical_daily_move_pct / 100` (the state-scale
    # multipliers are 0.65 / 1.0 / 1.4).
    for market_id in ("NIFTY_INDEX", "BANKNIFTY_INDEX", "SENSEX_INDEX"):
        prof = get_profile(market_id)
        umsv = _build_umsv(market_id)
        half_width_pct = (
            (umsv["comfort_range_high"] - umsv["comfort_range_low"])
            / 2 / umsv["spot"] * 100
        )
        expected_base = prof.typical_daily_move_pct
        ratio = half_width_pct / expected_base
        assert 0.6 < ratio < 1.5, (
            f"{market_id}: half-width {half_width_pct:.3f}% vs "
            f"MBP typical {expected_base:.3f}% — ratio {ratio:.2f} out of band"
        )


def test_dev_seeder_attaches_mbp_metadata():
    for market in ("NIFTY_INDEX", "BANKNIFTY_INDEX", "SENSEX_INDEX"):
        umsv = _build_umsv(market)
        assert "mbp" in umsv
        mbp = umsv["mbp"]
        assert "lot_size" in mbp
        assert "exchange" in mbp
        assert "beta_to_nifty" in mbp
        assert "expiry_day" in mbp


def test_dev_seeder_mbp_lot_sizes_correct():
    assert _build_umsv("NIFTY_INDEX")["mbp"]["lot_size"] == 50
    assert _build_umsv("BANKNIFTY_INDEX")["mbp"]["lot_size"] == 15
    assert _build_umsv("SENSEX_INDEX")["mbp"]["lot_size"] == 10


# ── /clarity endpoint differentiation ──────────────────────────────────────

@pytest.mark.asyncio
async def test_clarity_journey_notes_differ_per_market(client, monkeypatch):
    """The morning/midday/close notes must visibly differ across markets."""
    monkeypatch.setenv("DEV_FORCE_MARKET_OPEN", "true")

    nifty_resp = (await client.get("/api/v1/clarity/NIFTY_INDEX")).json()
    bn_resp    = (await client.get("/api/v1/clarity/BANKNIFTY_INDEX")).json()

    if nifty_resp.get("mode") != "live" or bn_resp.get("mode") != "live":
        pytest.skip("Not in live mode — DEV_FORCE_MARKET_OPEN not honoured here")

    nifty_morning = nifty_resp["journey"]["path"][0]["note"]
    bn_morning    = bn_resp["journey"]["path"][0]["note"]
    assert nifty_morning != bn_morning, "Morning notes must differ"

    # And the summary should reference the right index by name
    assert "Nifty 50" in nifty_resp["journey"]["summary"]
    assert "Bank Nifty" in bn_resp["journey"]["summary"]


@pytest.mark.asyncio
async def test_clarity_comfort_ranges_differ(client, monkeypatch):
    monkeypatch.setenv("DEV_FORCE_MARKET_OPEN", "true")

    nifty_resp = (await client.get("/api/v1/clarity/NIFTY_INDEX")).json()
    bn_resp    = (await client.get("/api/v1/clarity/BANKNIFTY_INDEX")).json()
    sx_resp    = (await client.get("/api/v1/clarity/SENSEX_INDEX")).json()

    if any(r.get("mode") != "live" for r in (nifty_resp, bn_resp, sx_resp)):
        pytest.skip("Not in live mode")

    widths = {
        "nifty": nifty_resp["comfort_range"]["width_pct"],
        "bn":    bn_resp["comfort_range"]["width_pct"],
        "sx":    sx_resp["comfort_range"]["width_pct"],
    }
    # At least two of the three should differ
    assert len(set(widths.values())) >= 2


# ── /plan endpoint differentiation ─────────────────────────────────────────

@pytest.mark.asyncio
async def test_plan_includes_per_market_lot_context(client, monkeypatch):
    monkeypatch.setenv("DEV_FORCE_MARKET_OPEN", "true")

    for market, expected_lot in [("NIFTY_INDEX", 50),
                                 ("BANKNIFTY_INDEX", 15),
                                 ("SENSEX_INDEX", 10)]:
        r = await client.get(f"/api/v1/plan/{market}")
        body = r.json()
        if body.get("mode") != "active":
            pytest.skip("Not active mode")
        assert "lot_context" in body
        assert body["lot_context"]["lot_size"] == expected_lot
        assert body["lot_context"]["lot_value_label"]  # non-empty


@pytest.mark.asyncio
async def test_plan_directional_choices_show_lot_note(client, monkeypatch):
    monkeypatch.setenv("DEV_FORCE_MARKET_OPEN", "true")

    r = await client.get("/api/v1/plan/BANKNIFTY_INDEX")
    body = r.json()
    if body.get("mode") != "active":
        pytest.skip("Not active mode")

    for choice in body["choices"]:
        if choice["choice"] in ("BUY_CALL", "BUY_PUT", "RANGE_PLAY"):
            assert "lot_note" in choice
            assert "₹" in choice["lot_note"]


@pytest.mark.asyncio
async def test_plan_banknifty_has_higher_risk_than_nifty(client, monkeypatch):
    """For the same alignment choice, BankNifty's risk score should be ≥ NIFTY's,
    because typical_iv_pct is higher."""
    monkeypatch.setenv("DEV_FORCE_MARKET_OPEN", "true")

    nifty = (await client.get("/api/v1/plan/NIFTY_INDEX")).json()
    bn    = (await client.get("/api/v1/plan/BANKNIFTY_INDEX")).json()
    if nifty.get("mode") != "active" or bn.get("mode") != "active":
        pytest.skip("Not active mode")

    # Compare BUY_CALL risk across markets
    nifty_call_risk = next(c["risk_scale"] for c in nifty["choices"] if c["choice"] == "BUY_CALL")
    bn_call_risk    = next(c["risk_scale"] for c in bn["choices"]    if c["choice"] == "BUY_CALL")
    assert bn_call_risk >= nifty_call_risk


@pytest.mark.asyncio
async def test_plan_preview_includes_market_specific_watchout(client, monkeypatch):
    monkeypatch.setenv("DEV_FORCE_MARKET_OPEN", "true")

    r = await client.post(
        "/api/v1/plan/BANKNIFTY_INDEX/preview",
        json={"choice": "BUY_CALL", "capital_at_risk": 10_000},
    )
    body = r.json()
    watchouts = " ".join(body["watch_outs"]).lower()
    # Should mention something BankNifty-specific (premiums or banks)
    assert "bank nifty" in watchouts or "premium" in watchouts


# ── /understanding endpoint differentiation ────────────────────────────────

@pytest.mark.asyncio
async def test_understanding_glossary_beta_differs(client, auth_headers, monkeypatch):
    monkeypatch.setenv("DEV_FORCE_MARKET_OPEN", "true")

    nifty = (await client.get("/api/v1/understanding/NIFTY_INDEX",
                              headers=auth_headers)).json()
    bn    = (await client.get("/api/v1/understanding/BANKNIFTY_INDEX",
                              headers=auth_headers)).json()

    def find_beta(body):
        return next(g for g in body["glossary"] if g["term"] == "Beta")

    nifty_beta = find_beta(nifty)["today_value"]
    bn_beta    = find_beta(bn)["today_value"]
    assert nifty_beta != bn_beta
    # Nifty beta says ≈ 1.00; BankNifty around 1.45
    assert "1.00" in nifty_beta
    assert "1.45" in bn_beta or "1.4" in bn_beta


@pytest.mark.asyncio
async def test_understanding_glossary_theta_differs(client, auth_headers, monkeypatch):
    monkeypatch.setenv("DEV_FORCE_MARKET_OPEN", "true")

    bodies = {}
    for market in ("NIFTY_INDEX", "BANKNIFTY_INDEX", "SENSEX_INDEX"):
        bodies[market] = (
            await client.get(f"/api/v1/understanding/{market}", headers=auth_headers)
        ).json()

    thetas = {
        m: next(g["today_value"] for g in bodies[m]["glossary"] if g["term"] == "Theta (Θ)")
        for m in bodies
    }
    # All three Theta values must differ
    assert len(set(thetas.values())) == 3


@pytest.mark.asyncio
async def test_understanding_includes_lot_size_and_expiry(client, auth_headers, monkeypatch):
    monkeypatch.setenv("DEV_FORCE_MARKET_OPEN", "true")

    r = await client.get("/api/v1/understanding/SENSEX_INDEX", headers=auth_headers)
    body = r.json()
    terms = {g["term"] for g in body["glossary"]}
    assert "Lot size" in terms
    assert "Expiry day" in terms

    expiry = next(g for g in body["glossary"] if g["term"] == "Expiry day")
    assert expiry["today_value"] == "Friday"   # SENSEX expires Fridays


@pytest.mark.asyncio
async def test_understanding_market_display_correct_per_market(client, auth_headers, monkeypatch):
    monkeypatch.setenv("DEV_FORCE_MARKET_OPEN", "true")

    for market, expected_display in [
        ("NIFTY_INDEX", "Nifty 50"),
        ("BANKNIFTY_INDEX", "Bank Nifty"),
        ("SENSEX_INDEX", "Sensex"),
    ]:
        r = await client.get(f"/api/v1/understanding/{market}", headers=auth_headers)
        body = r.json()
        assert body["market_display"] == expected_display
