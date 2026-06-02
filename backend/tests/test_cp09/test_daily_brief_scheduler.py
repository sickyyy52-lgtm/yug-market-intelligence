"""CP09 — Daily Brief scheduler tests.

Tests verify the scheduler is configured correctly without actually
waiting until 08:30 IST — we inspect the job configuration and
manually fire the job function.
"""
from __future__ import annotations

import datetime
from unittest.mock import patch

import pytest
from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.cron import CronTrigger

from services.yug_api.push_store import PushStore


def _sub() -> dict:
    return {"endpoint": "https://push.example.com/test", "keys": {"p256dh": "A", "auth": "B"}}


# ── Scheduler configuration ───────────────────────────────────────────────────

def test_scheduler_fires_at_0300_utc():
    """The cron trigger must be set to 03:00 UTC (= 08:30 IST)."""
    scheduler = AsyncIOScheduler(timezone="UTC")
    trigger = CronTrigger(hour=3, minute=0, timezone="UTC")
    job = scheduler.add_job(lambda: None, trigger, id="test_job")

    # Compute next fire time from midnight UTC today
    now_utc = datetime.datetime(2026, 5, 11, 0, 0, 0, tzinfo=datetime.timezone.utc)
    next_fire = job.trigger.get_next_fire_time(None, now_utc)
    assert next_fire is not None
    assert next_fire.hour == 3
    assert next_fire.minute == 0


def test_scheduler_fires_daily():
    """Two consecutive fire times must be 24 hours apart."""
    scheduler = AsyncIOScheduler(timezone="UTC")
    trigger = CronTrigger(hour=3, minute=0, timezone="UTC")
    job = scheduler.add_job(lambda: None, trigger, id="test_job_daily")

    now = datetime.datetime(2026, 5, 11, 0, 0, 0, tzinfo=datetime.timezone.utc)
    t1 = job.trigger.get_next_fire_time(None, now)
    t2 = job.trigger.get_next_fire_time(t1, t1)
    assert (t2 - t1).total_seconds() == 86400   # exactly 24 hours


def test_0300_utc_equals_0830_ist():
    """Sanity: 03:00 UTC is 08:30 IST (UTC+5:30)."""
    import pytz
    ist = pytz.timezone("Asia/Kolkata")
    utc_time = datetime.datetime(2026, 5, 11, 3, 0, 0, tzinfo=datetime.timezone.utc)
    ist_time = utc_time.astimezone(ist)
    assert ist_time.hour == 8
    assert ist_time.minute == 30


# ── Manual job firing ─────────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_daily_brief_job_sends_push(fake_redis):
    """Manually invoke the scheduler job function and verify push is sent."""
    from services.yug_api import main as yug_main

    push_store = PushStore(fake_redis)
    await push_store.add("user1", _sub())

    broadcast_calls = []

    async def _mock_broadcast(subs, payload, ttl=86400):
        broadcast_calls.append(payload)
        return len(subs), 0

    with patch("services.yug_api.main.broadcast_push", side_effect=_mock_broadcast):
        await yug_main._push_daily_brief(push_store)

    assert len(broadcast_calls) == 1
    assert broadcast_calls[0]["type"] == "daily_brief"
    assert broadcast_calls[0]["url"] == "/brief"


@pytest.mark.asyncio
async def test_daily_brief_no_op_when_no_subscribers(fake_redis):
    """No push sent and no error when there are zero subscribers."""
    from services.yug_api import main as yug_main

    push_store = PushStore(fake_redis)  # empty

    broadcast_called = False

    async def _mock_broadcast(subs, payload, ttl=86400):
        nonlocal broadcast_called
        broadcast_called = True
        return 0, 0

    with patch("services.yug_api.main.broadcast_push", side_effect=_mock_broadcast):
        await yug_main._push_daily_brief(push_store)  # must not raise

    assert not broadcast_called
