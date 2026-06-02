"""CP3: /brief endpoint integration tests.

Confirms the brief now reads from the Historian (yesterday is real).
"""
from __future__ import annotations

import pytest

from services.yug_api.historian import Historian
from services.yug_api.historian.models import DayRecord, MarketDaySummary


def _ms(market_id, close_price=24800.0, change=0.3) -> MarketDaySummary:
    return MarketDaySummary(
        market_id=market_id,
        display_name={"NIFTY_INDEX": "Nifty 50",
                       "BANKNIFTY_INDEX": "Bank Nifty",
                       "SENSEX_INDEX": "Sensex"}.get(market_id, market_id),
        open_price=close_price - close_price * change / 100,
        high_price=close_price + 50, low_price=close_price - 50,
        close_price=close_price, change_pct=change,
        final_signal_state="BULLISH",
        transitions=[], states_held={"BULLISH": 18000},
        outcome="held", outcome_label="matched the up move",
        morning_comfort_low=close_price - 100,
        morning_comfort_high=close_price + 100,
        stayed_in_range_pct=82.0,
        captured_at_ts=999,
    )


@pytest.mark.asyncio
async def test_brief_weekday_returns_real_yesterday(client, auth_headers, fake_redis, monkeypatch):
    # Tuesday 2026-05-19 — yesterday is Monday 2026-05-18
    monkeypatch.setenv("MARKET_CLOCK_NOW", "2026-05-19T11:00:00+05:30")
    monkeypatch.delenv("DEV_FORCE_MARKET_OPEN", raising=False)

    # Seed yesterday's DayRecord
    historian = Historian(fake_redis)
    rec = DayRecord(
        trading_day="2026-05-18",
        weekday_name="Monday",
        markets={
            "NIFTY_INDEX":     _ms("NIFTY_INDEX",     24890, 0.36),
            "BANKNIFTY_INDEX": _ms("BANKNIFTY_INDEX", 52450, 0.51),
            "SENSEX_INDEX":    _ms("SENSEX_INDEX",    81400, 0.28),
        },
        moments=[{"time": "10:30 IST", "note": "Bank Nifty led the rally"}],
        composed_story=["Markets opened firm.", "Bank Nifty led the move."],
        captured_at_ts=999,
    )
    await historian.write_day_record(rec)

    r = await client.get("/api/v1/brief", headers=auth_headers)
    body = r.json()
    assert r.status_code == 200
    assert body["mode"] == "weekday"
    assert body["yesterday"] is not None
    assert body["yesterday"]["closes"][0]["close"] == 24890.0   # Real number, not stub
    assert "Markets opened firm." in body["yesterday"]["story"]


@pytest.mark.asyncio
async def test_brief_greeting_uses_signed_in_users_first_name(client, fake_redis, monkeypatch):
    monkeypatch.setenv("MARKET_CLOCK_NOW", "2026-05-19T09:30:00+05:30")
    monkeypatch.delenv("DEV_FORCE_MARKET_OPEN", raising=False)

    signup = await client.post(
        "/api/v1/auth/signup",
        json={
            "full_name": "Aditya Shelar",
            "email": "brief_name@test.com",
            "phone_number": "+91 98765 43210",
            "password": "TestPass123",
        },
    )
    assert signup.status_code == 200
    headers = {"Authorization": f"Bearer {signup.json()['access_token']}"}

    r = await client.get("/api/v1/brief", headers=headers)
    body = r.json()
    assert r.status_code == 200
    assert body["greeting"] == "Good Morning, Aditya"


@pytest.mark.asyncio
async def test_brief_weekday_first_run_when_no_history(client, auth_headers, monkeypatch):
    """No DayRecord written yet → first-run message (no fake yesterday)."""
    monkeypatch.setenv("MARKET_CLOCK_NOW", "2026-05-18T10:00:00+05:30")
    monkeypatch.delenv("DEV_FORCE_MARKET_OPEN", raising=False)

    r = await client.get("/api/v1/brief", headers=auth_headers)
    body = r.json()
    assert r.status_code == 200
    assert body["mode"] == "weekday"
    assert body["yesterday"] is None
    assert body["data_freshness"] == "first_day"
    assert "first" in (body.get("first_run_message") or "").lower()


@pytest.mark.asyncio
async def test_brief_weekend_returns_week_record(client, auth_headers, fake_redis, monkeypatch):
    """On a Saturday with a WeekRecord present, brief returns weekend mode."""
    from services.yug_api.historian.models import MarketWeekSummary, WeekRecord
    historian = Historian(fake_redis)

    wsum = MarketWeekSummary(
        market_id="NIFTY_INDEX", display_name="Nifty 50",
        open_monday=24500, close_friday=24890,
        high_week=24960, low_week=24400,
        change_pct_week=1.59,
        daily_states=[
            {"day": "Mon", "state": "BULLISH", "outcome": "held",   "close": 24700, "change_pct": 0.5},
            {"day": "Tue", "state": "BULLISH", "outcome": "held",   "close": 24750, "change_pct": 0.2},
            {"day": "Wed", "state": "NEUTRAL", "outcome": "matched", "close": 24760, "change_pct": 0.0},
            {"day": "Thu", "state": "BULLISH", "outcome": "held",   "close": 24830, "change_pct": 0.3},
            {"day": "Fri", "state": "BULLISH", "outcome": "held",   "close": 24890, "change_pct": 0.2},
        ],
        held_count=4, missed_count=0, chop_avoided_count=0,
    )
    wr = WeekRecord(
        week_start="2026-05-11", week_end="2026-05-15",
        markets={"NIFTY_INDEX": wsum},
        moments_of_week=[{"time": "Wed", "note": "RBI policy uneventful"}],
        composed_story=["Nifty had a strong week — closed +1.59%."],
        next_week_calendar=[],
        captured_at_ts=999,
    )
    await historian.write_week_record(wr)

    # Saturday 2026-05-16
    monkeypatch.setenv("MARKET_CLOCK_NOW", "2026-05-16T11:00:00+05:30")
    monkeypatch.delenv("DEV_FORCE_MARKET_OPEN", raising=False)

    r = await client.get("/api/v1/brief", headers=auth_headers)
    body = r.json()
    assert r.status_code == 200
    assert body["mode"] == "weekend"
    assert body["data_freshness"] == "frozen"
    assert body["week"]["table"][0]["change_pct"] == 1.59
    assert "Nifty had a strong week" in body["week"]["story"][0]


@pytest.mark.asyncio
async def test_brief_weekend_no_data_says_so_honestly(client, auth_headers, monkeypatch):
    monkeypatch.setenv("MARKET_CLOCK_NOW", "2026-05-16T11:00:00+05:30")
    monkeypatch.delenv("DEV_FORCE_MARKET_OPEN", raising=False)

    r = await client.get("/api/v1/brief", headers=auth_headers)
    body = r.json()
    assert body["mode"] == "weekend"
    assert body["data_freshness"] == "unavailable"
    assert "first week" in body["message"]


@pytest.mark.asyncio
async def test_brief_uses_overnight_cues_when_available(client, auth_headers, fake_redis, monkeypatch):
    monkeypatch.setenv("MARKET_CLOCK_NOW", "2026-05-19T08:00:00+05:30")
    monkeypatch.delenv("DEV_FORCE_MARKET_OPEN", raising=False)

    historian = Historian(fake_redis)
    await historian.write_overnight_cues("2026-05-19", {"cues": [
        {"label": "S&P 500", "value": "+0.42%"},
        {"label": "Crude (WTI)", "value": "−1.10%", "note": "barrel"},
    ]})
    # Also seed yesterday so we get a full weekday brief (not first-run)
    rec = DayRecord(
        trading_day="2026-05-18", weekday_name="Monday",
        markets={"NIFTY_INDEX": _ms("NIFTY_INDEX", 24890, 0.3)},
        moments=[], composed_story=["a"], captured_at_ts=1,
    )
    await historian.write_day_record(rec)

    r = await client.get("/api/v1/brief", headers=auth_headers)
    body = r.json()
    labels = [c["label"] for c in body["while_you_slept"]]
    assert "S&P 500" in labels


@pytest.mark.asyncio
async def test_brief_shows_unavailable_when_cues_missing(client, auth_headers, fake_redis, monkeypatch):
    monkeypatch.setenv("MARKET_CLOCK_NOW", "2026-05-19T08:00:00+05:30")
    monkeypatch.delenv("DEV_FORCE_MARKET_OPEN", raising=False)

    historian = Historian(fake_redis)
    rec = DayRecord(
        trading_day="2026-05-18", weekday_name="Monday",
        markets={"NIFTY_INDEX": _ms("NIFTY_INDEX", 24890, 0.3)},
        moments=[], composed_story=["a"], captured_at_ts=1,
    )
    await historian.write_day_record(rec)

    r = await client.get("/api/v1/brief", headers=auth_headers)
    body = r.json()
    # while_you_slept[0] should have value="unavailable" honestly
    cues = body["while_you_slept"]
    assert any(c.get("value") == "unavailable" for c in cues)


# ── Admin endpoints ─────────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_admin_can_trigger_day_snapshot(client, admin_headers, monkeypatch):
    monkeypatch.setenv("DEV_FORCE_MARKET_OPEN", "true")

    # First seed UMSV so snapshot has data
    from services.yug_api.dev_seeder import seed_once
    from services.yug_api.umsv_store import UMSVStore
    # The fixture already configured umsv_store, but the seeder writes through
    # the same redis — so we re-seed for safety.

    r = await client.post("/api/v1/admin/historian/snapshot-day", headers=admin_headers)
    assert r.status_code == 200
    body = r.json()
    assert "trading_day" in body
    assert len(body["markets_snapshotted"]) == 3


@pytest.mark.asyncio
async def test_admin_snapshot_requires_admin_scope(client, auth_headers):
    r = await client.post("/api/v1/admin/historian/snapshot-day", headers=auth_headers)
    assert r.status_code == 403


@pytest.mark.asyncio
async def test_admin_read_day_record_404_when_missing(client, admin_headers):
    r = await client.get("/api/v1/admin/historian/day/2099-01-01", headers=admin_headers)
    assert r.status_code == 404
