"""CP4: /understanding endpoint — real Greeks values + provenance."""
from __future__ import annotations

import pytest


@pytest.mark.asyncio
async def test_understanding_returns_real_greeks_for_each_market(client, auth_headers):
    """Glossary now carries actual per-market values, not generic strings."""
    bodies = {}
    for market in ("NIFTY_INDEX", "BANKNIFTY_INDEX", "SENSEX_INDEX"):
        r = await client.get(f"/api/v1/understanding/{market}", headers=auth_headers)
        assert r.status_code == 200
        bodies[market] = r.json()

    # Pull out Theta values for each market
    def theta_of(body):
        return next(g for g in body["glossary"] if g["term"].startswith("Theta"))["today_value"]

    n_theta  = theta_of(bodies["NIFTY_INDEX"])
    bn_theta = theta_of(bodies["BANKNIFTY_INDEX"])
    sx_theta = theta_of(bodies["SENSEX_INDEX"])

    # All three theta strings must be different — proves real per-market math ran
    assert n_theta != bn_theta
    assert bn_theta != sx_theta
    assert n_theta != sx_theta
    # All include a rupee amount
    assert "₹" in n_theta and "₹" in bn_theta


@pytest.mark.asyncio
async def test_understanding_carries_provenance_metadata(client, auth_headers):
    r = await client.get("/api/v1/understanding/NIFTY_INDEX", headers=auth_headers)
    body = r.json()
    assert "provenance" in body
    assert "provenance_label" in body
    assert "last_updated_ts" in body


@pytest.mark.asyncio
async def test_glossary_entries_have_provenance(client, auth_headers):
    r = await client.get("/api/v1/understanding/NIFTY_INDEX", headers=auth_headers)
    body = r.json()
    # Every entry that came from market data should carry a provenance field
    for entry in body["glossary"]:
        # Lot size + Expiry day are structural — they're "live" forever
        assert entry.get("provenance") in (
            "live", "as_of_close", "last_seen_friday", "synthesized", "unavailable",
        )


@pytest.mark.asyncio
async def test_greeks_snapshot_exposed_in_response(client, auth_headers):
    r = await client.get("/api/v1/understanding/BANKNIFTY_INDEX", headers=auth_headers)
    body = r.json()
    gs = body.get("greeks_snapshot")
    assert gs is not None
    assert "atm_strike" in gs
    assert "delta_call" in gs
    assert "theta_per_day" in gs
    assert "vega" in gs
    assert gs["days_to_expiry"] >= 1


@pytest.mark.asyncio
async def test_iv_glossary_entry_includes_rank(client, auth_headers):
    """IV entry should have a rank percentile and a label."""
    r = await client.get("/api/v1/understanding/NIFTY_INDEX", headers=auth_headers)
    body = r.json()
    iv_entry = next(g for g in body["glossary"] if g["term"].startswith("Implied"))
    # In dev mode synth-history bootstraps with 30 samples so rank is shown
    assert "rank" in iv_entry["today_value"] or "calibrating" in iv_entry["today_value"]


@pytest.mark.asyncio
async def test_oi_glossary_entry_shows_real_strikes(client, auth_headers):
    r = await client.get("/api/v1/understanding/NIFTY_INDEX", headers=auth_headers)
    body = r.json()
    oi_entry = next(g for g in body["glossary"] if g["term"].startswith("Open"))
    val = oi_entry["today_value"]
    assert "Calls peak" in val
    assert "Puts peak" in val
    assert "contracts" in val


@pytest.mark.asyncio
async def test_concept_of_week_appears_on_weekend(client, auth_headers, monkeypatch):
    monkeypatch.setenv("MARKET_CLOCK_NOW", "2026-05-17T12:00:00+05:30")   # Sunday
    monkeypatch.delenv("DEV_FORCE_MARKET_OPEN", raising=False)

    r = await client.get("/api/v1/understanding/NIFTY_INDEX", headers=auth_headers)
    body = r.json()
    assert body["session_state"] == "WEEKEND"
    assert body["concept_of_week"] is not None
    cw = body["concept_of_week"]
    assert "title" in cw
    assert "summary" in cw
    assert isinstance(cw["explanation"], list) and len(cw["explanation"]) >= 3
    assert "takeaway" in cw


@pytest.mark.asyncio
async def test_concept_of_week_not_present_during_live(client, auth_headers, monkeypatch):
    monkeypatch.setenv("DEV_FORCE_MARKET_OPEN", "true")
    r = await client.get("/api/v1/understanding/NIFTY_INDEX", headers=auth_headers)
    body = r.json()
    assert body["concept_of_week"] is None


@pytest.mark.asyncio
async def test_provenance_changes_with_session_state(client, auth_headers, monkeypatch):
    """Live session → 'synthesized' (in dev) or 'live'; weekend → 'last_seen_friday'."""
    monkeypatch.setenv("DEV_FORCE_MARKET_OPEN", "true")
    r1 = await client.get("/api/v1/understanding/NIFTY_INDEX", headers=auth_headers)
    live_prov = r1.json()["provenance"]

    monkeypatch.delenv("DEV_FORCE_MARKET_OPEN", raising=False)
    monkeypatch.setenv("MARKET_CLOCK_NOW", "2026-05-17T12:00:00+05:30")   # Sunday
    r2 = await client.get("/api/v1/understanding/NIFTY_INDEX", headers=auth_headers)
    weekend_prov = r2.json()["provenance"]

    assert live_prov != weekend_prov
    assert weekend_prov == "last_seen_friday"


@pytest.mark.asyncio
async def test_lot_size_entry_always_live(client, auth_headers, monkeypatch):
    """Structural facts like lot size don't change with session — always 'live'."""
    monkeypatch.setenv("MARKET_CLOCK_NOW", "2026-05-17T12:00:00+05:30")
    monkeypatch.delenv("DEV_FORCE_MARKET_OPEN", raising=False)

    r = await client.get("/api/v1/understanding/NIFTY_INDEX", headers=auth_headers)
    body = r.json()
    lot_entry = next(g for g in body["glossary"] if g["term"] == "Lot size")
    assert lot_entry["provenance"] == "live"
