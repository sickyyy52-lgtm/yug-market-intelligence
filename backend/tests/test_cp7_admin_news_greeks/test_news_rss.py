"""RSS news fetcher tests."""
from __future__ import annotations

from unittest.mock import patch, AsyncMock

import pytest

_SAMPLE_RSS = """<?xml version="1.0"?>
<rss version="2.0"><channel>
  <title>Sample Feed</title>
  <item>
    <title>Nifty hits new high on FII flows</title>
    <link>https://example.com/n1</link>
    <pubDate>Mon, 26 May 2026 10:00:00 +0000</pubDate>
    <description>&lt;p&gt;Market rallies on...&lt;/p&gt;</description>
  </item>
  <item>
    <title>Bank Nifty diverges sharply</title>
    <link>https://example.com/n2</link>
    <pubDate>Mon, 26 May 2026 09:30:00 +0000</pubDate>
    <description>Banking stocks underperform</description>
  </item>
</channel></rss>"""

_MALFORMED_RSS = "<not valid xml at all"


@pytest.mark.asyncio
async def test_parse_rss_extracts_headlines():
    from services.yug_api.historian.news_rss import _parse_rss
    items = _parse_rss(_SAMPLE_RSS, "Test")
    assert len(items) == 2
    assert items[0]["title"] == "Nifty hits new high on FII flows"
    assert items[0]["url"] == "https://example.com/n1"
    assert items[0]["source"] == "Test"
    # HTML stripped from summary
    assert "<p>" not in items[0]["summary"]
    assert "Market rallies" in items[0]["summary"]


@pytest.mark.asyncio
async def test_parse_rss_handles_malformed_xml():
    from services.yug_api.historian.news_rss import _parse_rss
    assert _parse_rss(_MALFORMED_RSS, "Test") == []


@pytest.mark.asyncio
async def test_dedupe_and_sort():
    from services.yug_api.historian.news_rss import _dedupe_and_sort
    items = [
        {"url": "https://a.com/1", "published_iso": "2026-05-26T10:00:00+00:00", "title": "A"},
        {"url": "https://a.com/1", "published_iso": "2026-05-26T11:00:00+00:00", "title": "A dup"},
        {"url": "https://b.com/2", "published_iso": "2026-05-26T12:00:00+00:00", "title": "B"},
        {"url": "", "title": "no url"},
    ]
    result = _dedupe_and_sort(items)
    assert len(result) == 2
    assert result[0]["title"] == "B"     # newest first
    assert result[1]["title"] == "A"


@pytest.mark.asyncio
async def test_fetch_all_headlines_survives_all_sources_failing():
    """If every RSS source fails, we return [] — we never crash."""
    from services.yug_api.historian import news_rss

    async def boom(*a, **k):
        raise RuntimeError("simulated network failure")

    with patch.object(news_rss, "_fetch_one_source", side_effect=boom):
        result = await news_rss.fetch_all_headlines()
    assert result == []


@pytest.mark.asyncio
async def test_store_and_read_round_trip(fake_redis):
    from services.yug_api.historian.news_rss import store_headlines, read_headlines
    payload = [
        {"title": "T1", "url": "https://x.com/1", "source": "X",
         "published_iso": "2026-05-26T10:00:00+00:00", "summary": ""},
    ]
    await store_headlines(fake_redis, "2026-05-26", payload)
    out = await read_headlines(fake_redis, "2026-05-26")
    assert out == payload


@pytest.mark.asyncio
async def test_read_returns_none_when_absent(fake_redis):
    from services.yug_api.historian.news_rss import read_headlines
    assert await read_headlines(fake_redis, "2099-01-01") is None


@pytest.mark.asyncio
async def test_partial_source_failure_still_returns_data():
    """If 1 of N sources fails, we keep the others."""
    from services.yug_api.historian import news_rss

    call_count = 0
    async def flaky(client, name, url):
        nonlocal call_count
        call_count += 1
        if call_count == 1:
            raise RuntimeError("first source down")
        return [{"title": f"From {name}", "url": f"https://{name}.com",
                 "source": name, "published_iso": "2026-05-26T10:00:00+00:00",
                 "summary": ""}]

    with patch.object(news_rss, "_fetch_one_source", side_effect=flaky):
        result = await news_rss.fetch_all_headlines(
            sources=[("A", "x"), ("B", "y"), ("C", "z")],
        )
    assert len(result) == 2  # one source failed, two succeeded
