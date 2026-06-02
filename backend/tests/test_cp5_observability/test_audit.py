"""CP5: audit log — append-only, queryable, written by stability transitions."""
from __future__ import annotations

import pytest

from services.yug_api.audit import (
    configure_audit, get_audit, record_transition,
)


@pytest.mark.asyncio
async def test_record_transition_appends_to_redis(fake_redis):
    configure_audit(fake_redis)
    await record_transition(
        market_id="NIFTY_INDEX",
        from_state="NEUTRAL", to_state="BULLISH",
        held_seconds=900, raw_state="BULLISH", candidate_age_s=605,
        bias_confidence=0.78, instability=0.18,
        session_id="2026-05-18|NIFTY_INDEX|NSE",
    )
    rows = await get_audit().get_recent("NIFTY_INDEX")
    assert len(rows) == 1
    assert rows[0]["from"] == "NEUTRAL"
    assert rows[0]["to"] == "BULLISH"
    assert rows[0]["bias_confidence"] == 0.78
    assert "session_id" in rows[0]
    assert "ts_iso" in rows[0]


@pytest.mark.asyncio
async def test_multiple_transitions_preserve_order(fake_redis):
    configure_audit(fake_redis)
    for from_s, to_s in [
        ("NEUTRAL", "BULLISH"),
        ("BULLISH", "STAND_ASIDE"),
        ("STAND_ASIDE", "NEUTRAL"),
    ]:
        await record_transition(
            market_id="NIFTY_INDEX",
            from_state=from_s, to_state=to_s,
            held_seconds=600, raw_state=to_s, candidate_age_s=605,
            bias_confidence=0.7, instability=0.2,
            session_id="2026-05-18|NIFTY_INDEX|NSE",
        )

    rows = await get_audit().get_recent("NIFTY_INDEX")
    assert len(rows) == 3
    assert rows[0]["to"] == "BULLISH"
    assert rows[1]["to"] == "STAND_ASIDE"
    assert rows[2]["to"] == "NEUTRAL"


@pytest.mark.asyncio
async def test_audit_per_market_isolated(fake_redis):
    configure_audit(fake_redis)
    await record_transition(
        market_id="NIFTY_INDEX", from_state="NEUTRAL", to_state="BULLISH",
        held_seconds=600, raw_state="BULLISH", candidate_age_s=605,
        bias_confidence=0.78, instability=0.18,
        session_id="2026-05-18|NIFTY_INDEX|NSE",
    )
    nifty_rows = await get_audit().get_recent("NIFTY_INDEX")
    bn_rows    = await get_audit().get_recent("BANKNIFTY_INDEX")
    assert len(nifty_rows) == 1
    assert len(bn_rows) == 0


@pytest.mark.asyncio
async def test_admin_endpoint_reads_audit(client, admin_headers, fake_redis):
    """The admin endpoint returns the full chronological list for a day."""
    configure_audit(fake_redis)
    await record_transition(
        market_id="NIFTY_INDEX", from_state="NEUTRAL", to_state="BULLISH",
        held_seconds=600, raw_state="BULLISH", candidate_age_s=605,
        bias_confidence=0.78, instability=0.18,
        session_id="2026-05-18|NIFTY_INDEX|NSE",
    )

    # Read for the current trading day
    from services.yug_api.market_session import MarketClock
    day = (MarketClock.trading_day() or MarketClock.now_ist().date()).isoformat()
    r = await client.get(f"/api/v1/admin/audit/signals/NIFTY_INDEX/{day}",
                          headers=admin_headers)
    assert r.status_code == 200
    body = r.json()
    assert body["count"] == 1
    assert body["transitions"][0]["from"] == "NEUTRAL"


@pytest.mark.asyncio
async def test_admin_audit_recent_endpoint(client, admin_headers, fake_redis):
    configure_audit(fake_redis)
    await record_transition(
        market_id="NIFTY_INDEX", from_state="NEUTRAL", to_state="BULLISH",
        held_seconds=600, raw_state="BULLISH", candidate_age_s=605,
        bias_confidence=0.78, instability=0.18,
        session_id="2026-05-18|NIFTY_INDEX|NSE",
    )
    r = await client.get("/api/v1/admin/audit/signals/NIFTY_INDEX/recent",
                          headers=admin_headers)
    assert r.status_code == 200
    body = r.json()
    assert body["count"] >= 1


@pytest.mark.asyncio
async def test_admin_audit_requires_admin_scope(client, auth_headers):
    """Non-admin tokens are rejected with 403."""
    r = await client.get("/api/v1/admin/audit/signals/NIFTY_INDEX/2026-05-18",
                          headers=auth_headers)
    assert r.status_code == 403


@pytest.mark.asyncio
async def test_record_transition_safe_when_not_configured():
    """If audit not configured, calls are no-op (no exception)."""
    import services.yug_api.audit.signal_audit as mod
    mod._INSTANCE = None  # type: ignore
    # Should not raise
    await record_transition(
        market_id="NIFTY_INDEX", from_state="NEUTRAL", to_state="BULLISH",
        held_seconds=600, raw_state="BULLISH", candidate_age_s=605,
        bias_confidence=0.78, instability=0.18,
        session_id="x|NIFTY_INDEX|NSE",
    )
