"""
CP6 — Consumer lifecycle tests.

Verifies stats(), cancellation behaviour, and the is_live_feed_enabled()
environment gate — all without touching real Dhan credentials.
"""
from __future__ import annotations

import asyncio
import os
from unittest.mock import AsyncMock, patch

import pytest

from services.yug_api.feed_consumer import DhanFeedConsumer, is_live_feed_enabled
from .conftest import MockTickAdapter, make_index_tick


# ── Stats ─────────────────────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_stats_reflect_ticks_ingested():
    ticks = [
        make_index_tick("NIFTY_INDEX"),
        make_index_tick("NIFTY_INDEX"),
        make_index_tick("BANKNIFTY_INDEX"),
    ]
    adapter = MockTickAdapter(ticks)
    consumer = DhanFeedConsumer(adapter=adapter)

    with patch("services.yug_api.feed_consumer.fh_mark_tick", new=AsyncMock()):
        await consumer.run()

    stats = consumer.stats()
    assert stats["ticks_ingested"] == 3


@pytest.mark.asyncio
async def test_stats_by_market_counts_per_market():
    ticks = [
        make_index_tick("NIFTY_INDEX"),
        make_index_tick("NIFTY_INDEX"),
        make_index_tick("BANKNIFTY_INDEX"),
        make_index_tick("SENSEX_INDEX"),
        make_index_tick("SENSEX_INDEX"),
        make_index_tick("SENSEX_INDEX"),
    ]
    adapter = MockTickAdapter(ticks)
    consumer = DhanFeedConsumer(adapter=adapter)

    with patch("services.yug_api.feed_consumer.fh_mark_tick", new=AsyncMock()):
        await consumer.run()

    by_market = consumer.stats()["by_market"]
    assert by_market["NIFTY_INDEX"] == 2
    assert by_market["BANKNIFTY_INDEX"] == 1
    assert by_market["SENSEX_INDEX"] == 3


@pytest.mark.asyncio
async def test_stats_zero_on_empty_feed():
    consumer = DhanFeedConsumer(adapter=MockTickAdapter([]))

    with patch("services.yug_api.feed_consumer.fh_mark_tick", new=AsyncMock()):
        await consumer.run()

    stats = consumer.stats()
    assert stats["ticks_ingested"] == 0
    assert stats["by_market"] == {}


# ── Cancellation / shutdown ───────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_cancellation_calls_adapter_disconnect():
    """Task cancellation must trigger adapter.disconnect()."""

    async def _infinite_stream():
        while True:
            yield make_index_tick("NIFTY_INDEX")
            await asyncio.sleep(0)  # yield control

    class InfiniteAdapter:
        def stream(self):
            return _infinite_stream()

        async def disconnect(self):
            self.disconnect_called = True

    adapter = InfiniteAdapter()
    adapter.disconnect_called = False
    consumer = DhanFeedConsumer(adapter=adapter)

    task = asyncio.create_task(
        _run_with_mock_fh(consumer)
    )
    await asyncio.sleep(0.01)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task

    assert adapter.disconnect_called


@pytest.mark.asyncio
async def test_cancellation_raises_cancelled_error():
    """CancelledError propagates out of run() so the task is properly cancelled."""

    async def _infinite_stream():
        while True:
            yield make_index_tick("NIFTY_INDEX")
            await asyncio.sleep(0)

    class MinimalAdapter:
        def stream(self): return _infinite_stream()
        async def disconnect(self): pass

    consumer = DhanFeedConsumer(adapter=MinimalAdapter())
    task = asyncio.create_task(_run_with_mock_fh(consumer))
    await asyncio.sleep(0.01)
    task.cancel()

    with pytest.raises(asyncio.CancelledError):
        await task


@pytest.mark.asyncio
async def test_run_completes_cleanly_when_stream_exhausted():
    """If the adapter's stream ends (e.g. test mock), run() returns normally."""
    consumer = DhanFeedConsumer(adapter=MockTickAdapter([make_index_tick("NIFTY_INDEX")]))

    with patch("services.yug_api.feed_consumer.fh_mark_tick", new=AsyncMock()):
        await consumer.run()  # must not raise


# ── Environment gate ──────────────────────────────────────────────────────────

def test_is_live_feed_disabled_without_env_var(monkeypatch):
    monkeypatch.delenv("DHAN_CLIENT_ID", raising=False)
    assert is_live_feed_enabled() is False


def test_is_live_feed_enabled_when_env_var_set(monkeypatch):
    monkeypatch.setenv("DHAN_CLIENT_ID", "test-client-123")
    assert is_live_feed_enabled() is True


def test_is_live_feed_disabled_on_empty_string(monkeypatch):
    monkeypatch.setenv("DHAN_CLIENT_ID", "")
    assert is_live_feed_enabled() is False


# ── Helpers ───────────────────────────────────────────────────────────────────

async def _run_with_mock_fh(consumer: DhanFeedConsumer) -> None:
    """Run consumer with feed_health.mark_tick mocked out."""
    with patch("services.yug_api.feed_consumer.fh_mark_tick", new=AsyncMock()):
        await consumer.run()
