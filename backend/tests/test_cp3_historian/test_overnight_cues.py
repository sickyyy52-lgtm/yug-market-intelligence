"""CP3: Overnight cues fetcher — verifies graceful failure + format.

These tests mock the HTTP layer (no real network calls during CI).
"""
from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from services.yug_api.historian.overnight import fetch_overnight_cues


def _yahoo_ok(meta_price=4150.0, prev_close=4120.0):
    """Build a fake Yahoo Finance response."""
    resp = MagicMock()
    resp.raise_for_status = MagicMock()
    resp.json = MagicMock(return_value={
        "chart": {"result": [{"meta": {
            "regularMarketPrice": meta_price,
            "chartPreviousClose":  prev_close,
        }}]}
    })
    return resp


@pytest.mark.asyncio
async def test_fetch_overnight_returns_all_labels(monkeypatch):
    """Even on success path, we should get one entry per requested symbol."""
    fake_resp = _yahoo_ok()
    mock_client = MagicMock()
    mock_client.__aenter__ = AsyncMock(return_value=mock_client)
    mock_client.__aexit__  = AsyncMock(return_value=None)
    mock_client.get = AsyncMock(return_value=fake_resp)

    with patch("services.yug_api.historian.overnight.httpx.AsyncClient",
               return_value=mock_client):
        cues = await fetch_overnight_cues()

    assert len(cues) >= 4   # all default symbols return a row
    assert all("label" in c and "value" in c for c in cues)


@pytest.mark.asyncio
async def test_fetch_overnight_graceful_on_http_error():
    """If Yahoo returns 500 / fails — values say 'unavailable' but rows are still present."""
    mock_client = MagicMock()
    mock_client.__aenter__ = AsyncMock(return_value=mock_client)
    mock_client.__aexit__  = AsyncMock(return_value=None)
    mock_client.get = AsyncMock(side_effect=RuntimeError("network down"))

    with patch("services.yug_api.historian.overnight.httpx.AsyncClient",
               return_value=mock_client):
        cues = await fetch_overnight_cues()

    assert all(c["value"] == "unavailable" for c in cues)
    # But the labels are still there — frontend can render placeholders
    assert any(c["label"] == "S&P 500" for c in cues)


@pytest.mark.asyncio
async def test_fetch_overnight_format_includes_sign():
    fake_resp_up = _yahoo_ok(meta_price=4200, prev_close=4100)   # +2.44%
    fake_resp_dn = _yahoo_ok(meta_price=4050, prev_close=4150)   # -2.41%

    responses = [fake_resp_up, fake_resp_dn, fake_resp_up, fake_resp_dn, fake_resp_up]
    mock_client = MagicMock()
    mock_client.__aenter__ = AsyncMock(return_value=mock_client)
    mock_client.__aexit__  = AsyncMock(return_value=None)
    mock_client.get = AsyncMock(side_effect=responses)

    with patch("services.yug_api.historian.overnight.httpx.AsyncClient",
               return_value=mock_client):
        cues = await fetch_overnight_cues()

    has_plus = any(c["value"].startswith("+") for c in cues if c["value"] != "unavailable")
    has_minus = any(c["value"].startswith("-") or c["value"].startswith("−")
                    for c in cues if c["value"] != "unavailable")
    assert has_plus
    # Note: format_pct uses "-" not "−" — but never both
    assert has_minus or any("-" in c["value"] for c in cues if c["value"] != "unavailable")


@pytest.mark.asyncio
async def test_fetch_overnight_partial_failure_some_unavailable():
    """If 2 of 5 succeed, the other 3 show 'unavailable' — never fake numbers."""
    fake_resp = _yahoo_ok()
    responses = [fake_resp, RuntimeError("fail"), fake_resp, RuntimeError("fail"), RuntimeError("fail")]
    mock_client = MagicMock()
    mock_client.__aenter__ = AsyncMock(return_value=mock_client)
    mock_client.__aexit__  = AsyncMock(return_value=None)

    async def maybe_raise(*args, **kwargs):
        r = responses.pop(0)
        if isinstance(r, Exception):
            raise r
        return r

    mock_client.get = AsyncMock(side_effect=maybe_raise)

    with patch("services.yug_api.historian.overnight.httpx.AsyncClient",
               return_value=mock_client):
        cues = await fetch_overnight_cues()

    ok_count = sum(1 for c in cues if c["value"] != "unavailable")
    unavail_count = sum(1 for c in cues if c["value"] == "unavailable")
    assert ok_count == 2
    assert unavail_count == 3
