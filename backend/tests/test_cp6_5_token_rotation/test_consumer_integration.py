"""CP6.5 — Consumer hot-reconnect tests."""
from __future__ import annotations

import asyncio
from unittest.mock import AsyncMock

import pytest

from services.yug_api.feed_consumer import DhanFeedConsumer


class _Adapter:
    """Mock adapter that exposes the request_reconnect contract."""

    def __init__(self) -> None:
        self.reconnect_called = 0

    async def stream(self):
        while True:
            await asyncio.sleep(0.01)
            yield  # never reached during these tests
            return

    async def disconnect(self) -> None:
        pass

    async def request_reconnect(self) -> None:
        self.reconnect_called += 1


@pytest.mark.asyncio
async def test_consumer_request_reconnect_delegates_to_adapter():
    adapter = _Adapter()
    consumer = DhanFeedConsumer(adapter=adapter)
    await consumer.request_reconnect()
    assert adapter.reconnect_called == 1


@pytest.mark.asyncio
async def test_consumer_request_reconnect_safe_when_adapter_unset():
    """Should not raise if the consumer hasn't started yet."""
    consumer = DhanFeedConsumer(adapter=None)
    await consumer.request_reconnect()  # must not raise


@pytest.mark.asyncio
async def test_consumer_request_reconnect_safe_when_adapter_lacks_method():
    """If the injected adapter doesn't support request_reconnect, no-op."""

    class _AdapterWithoutReconnect:
        async def stream(self):
            return
            yield  # pragma: no cover

        async def disconnect(self):
            pass

    consumer = DhanFeedConsumer(adapter=_AdapterWithoutReconnect())
    await consumer.request_reconnect()  # must not raise


@pytest.mark.asyncio
async def test_live_adapter_request_reconnect_closes_ws():
    """The production adapter's request_reconnect() must set self._ws to None
    so stream() drops into its reconnect path on the next iteration."""
    from services.yug_api.feed_consumer import _DhanWSAdapter

    import os
    os.environ["DHAN_CLIENT_ID"] = "test-cp6_5"
    adapter = _DhanWSAdapter()
    # Simulate an open WS by patching in a mock with an awaitable close()
    mock_ws = AsyncMock()
    adapter._ws = mock_ws

    await adapter.request_reconnect()

    assert adapter._ws is None
    mock_ws.close.assert_awaited_once()
