"""
CP6 — Consumer routing tests.

Verifies that DhanFeedConsumer correctly routes NormalizedTick objects
to the right ChainBuffer and records feed-health marks.  No real WS
connection is made — all tests use MockTickAdapter.
"""
from __future__ import annotations

import asyncio
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from services.igrix_ingestor.chain_buffer import ChainBuffer, get_buffer
from services.yug_api.feed_consumer import DhanFeedConsumer
from .conftest import MockTickAdapter, make_index_tick


# ── Helpers ───────────────────────────────────────────────────────────────────

def _fresh_buffer(market_id: str) -> ChainBuffer:
    """Replace the global buffer entry with a fresh one for test isolation."""
    from services.igrix_ingestor import chain_buffer as cb_module
    buf = ChainBuffer(market_id)
    cb_module._buffers[market_id] = buf
    return buf


# ── Routing to ChainBuffer ────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_nifty_tick_routed_to_nifty_buffer():
    buf = _fresh_buffer("NIFTY_INDEX")
    tick = make_index_tick("NIFTY_INDEX", ltp=24_000.0)
    adapter = MockTickAdapter([tick])
    consumer = DhanFeedConsumer(adapter=adapter)

    with patch("services.yug_api.feed_consumer.fh_mark_tick", new=AsyncMock()):
        await consumer.run()

    assert buf._spot == pytest.approx(24_000.0)


@pytest.mark.asyncio
async def test_banknifty_tick_routed_to_banknifty_buffer():
    buf = _fresh_buffer("BANKNIFTY_INDEX")
    tick = make_index_tick("BANKNIFTY_INDEX", ltp=52_000.0)
    adapter = MockTickAdapter([tick])
    consumer = DhanFeedConsumer(adapter=adapter)

    with patch("services.yug_api.feed_consumer.fh_mark_tick", new=AsyncMock()):
        await consumer.run()

    assert buf._spot == pytest.approx(52_000.0)


@pytest.mark.asyncio
async def test_sensex_tick_routed_to_sensex_buffer():
    buf = _fresh_buffer("SENSEX_INDEX")
    tick = make_index_tick("SENSEX_INDEX", ltp=80_000.0)
    adapter = MockTickAdapter([tick])
    consumer = DhanFeedConsumer(adapter=adapter)

    with patch("services.yug_api.feed_consumer.fh_mark_tick", new=AsyncMock()):
        await consumer.run()

    assert buf._spot == pytest.approx(80_000.0)


@pytest.mark.asyncio
async def test_multi_market_ticks_routed_to_separate_buffers():
    nifty_buf = _fresh_buffer("NIFTY_INDEX")
    bank_buf = _fresh_buffer("BANKNIFTY_INDEX")
    ticks = [
        make_index_tick("NIFTY_INDEX", ltp=24_100.0),
        make_index_tick("BANKNIFTY_INDEX", ltp=51_800.0),
    ]
    adapter = MockTickAdapter(ticks)
    consumer = DhanFeedConsumer(adapter=adapter)

    with patch("services.yug_api.feed_consumer.fh_mark_tick", new=AsyncMock()):
        await consumer.run()

    assert nifty_buf._spot == pytest.approx(24_100.0)
    assert bank_buf._spot == pytest.approx(51_800.0)


@pytest.mark.asyncio
async def test_multiple_nifty_ticks_last_ltp_wins():
    """ChainBuffer keeps the latest spot for INDEX ticks."""
    buf = _fresh_buffer("NIFTY_INDEX")
    ticks = [
        make_index_tick("NIFTY_INDEX", ltp=24_000.0),
        make_index_tick("NIFTY_INDEX", ltp=24_050.0),
        make_index_tick("NIFTY_INDEX", ltp=23_980.0),
    ]
    adapter = MockTickAdapter(ticks)
    consumer = DhanFeedConsumer(adapter=adapter)

    with patch("services.yug_api.feed_consumer.fh_mark_tick", new=AsyncMock()):
        await consumer.run()

    assert buf._spot == pytest.approx(23_980.0)


# ── Feed health mark_tick integration ────────────────────────────────────────

@pytest.mark.asyncio
async def test_mark_tick_called_once_per_tick():
    mock_mark = AsyncMock()
    ticks = [make_index_tick("NIFTY_INDEX", ltp=24_000.0)]
    adapter = MockTickAdapter(ticks)
    consumer = DhanFeedConsumer(adapter=adapter)

    with patch("services.yug_api.feed_consumer.fh_mark_tick", new=mock_mark):
        await consumer.run()

    mock_mark.assert_called_once_with("NIFTY_INDEX")


@pytest.mark.asyncio
async def test_mark_tick_called_with_correct_market_id():
    mock_mark = AsyncMock()
    ticks = [
        make_index_tick("NIFTY_INDEX"),
        make_index_tick("BANKNIFTY_INDEX"),
        make_index_tick("SENSEX_INDEX"),
    ]
    adapter = MockTickAdapter(ticks)
    consumer = DhanFeedConsumer(adapter=adapter)

    with patch("services.yug_api.feed_consumer.fh_mark_tick", new=mock_mark):
        await consumer.run()

    calls = [call.args[0] for call in mock_mark.call_args_list]
    assert "NIFTY_INDEX" in calls
    assert "BANKNIFTY_INDEX" in calls
    assert "SENSEX_INDEX" in calls


@pytest.mark.asyncio
async def test_mark_tick_called_three_times_for_three_ticks():
    mock_mark = AsyncMock()
    ticks = [make_index_tick("NIFTY_INDEX")] * 3
    adapter = MockTickAdapter(ticks)
    consumer = DhanFeedConsumer(adapter=adapter)

    with patch("services.yug_api.feed_consumer.fh_mark_tick", new=mock_mark):
        await consumer.run()

    assert mock_mark.call_count == 3


# ── No ticks (empty feed) ─────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_empty_adapter_completes_without_error():
    adapter = MockTickAdapter([])
    consumer = DhanFeedConsumer(adapter=adapter)

    with patch("services.yug_api.feed_consumer.fh_mark_tick", new=AsyncMock()):
        await consumer.run()  # must not raise
