"""Dhan option-chain cache tests."""
from __future__ import annotations

import json
import time

import pytest


_SAMPLE_DHAN_CHAIN = {
    "status": "success",
    "data": {
        "oc": {
            "24800.0": {
                "ce": {"last_price": 50.5, "oi": 12500, "implied_volatility": 14.2},
                "pe": {"last_price": 45.0, "oi": 18000, "implied_volatility": 14.0},
            },
            "24850.0": {
                "ce": {"last_price": 30.0, "oi": 9000, "implied_volatility": 13.8},
                "pe": {"last_price": 60.0, "oi": 15500, "implied_volatility": 14.1},
            },
        }
    },
}


def test_flatten_chain_parses_dhan_shape():
    from services.yug_api.dhan_chain_cache import _flatten_chain
    rows = _flatten_chain(_SAMPLE_DHAN_CHAIN)
    assert len(rows) == 2
    # Sorted by strike
    assert rows[0]["strike"] == 24800.0
    assert rows[1]["strike"] == 24850.0
    assert rows[0]["call_ltp"] == 50.5
    assert rows[0]["put_oi"] == 18000
    assert rows[0]["call_iv"] == 14.2


def test_flatten_chain_handles_empty():
    from services.yug_api.dhan_chain_cache import _flatten_chain
    assert _flatten_chain({}) == []
    assert _flatten_chain({"data": {}}) == []
    assert _flatten_chain({"data": {"oc": {}}}) == []


def test_flatten_chain_skips_bad_strikes():
    from services.yug_api.dhan_chain_cache import _flatten_chain
    bad = {"data": {"oc": {"notanumber": {"ce": {}, "pe": {}}}}}
    assert _flatten_chain(bad) == []


@pytest.mark.asyncio
async def test_read_cached_chain_returns_none_when_absent(fake_redis):
    from services.yug_api.dhan_chain_cache import read_cached_chain
    assert await read_cached_chain(fake_redis, "NIFTY_INDEX") is None


@pytest.mark.asyncio
async def test_read_cached_chain_roundtrip(fake_redis):
    from services.yug_api.dhan_chain_cache import read_cached_chain, _key
    payload = {"fetched_at_ts": int(time.time()),
               "chain": [{"strike": 24800.0, "call_ltp": 50.0}]}
    await fake_redis.setex(_key("NIFTY_INDEX"), 900, json.dumps(payload))
    chain = await read_cached_chain(fake_redis, "NIFTY_INDEX")
    assert chain == [{"strike": 24800.0, "call_ltp": 50.0}]


@pytest.mark.asyncio
async def test_cache_age_sec_returns_none_when_absent(fake_redis):
    from services.yug_api.dhan_chain_cache import cache_age_sec
    assert await cache_age_sec(fake_redis, "NIFTY_INDEX") is None


@pytest.mark.asyncio
async def test_cache_age_sec_reads_after_write(fake_redis):
    from services.yug_api.dhan_chain_cache import cache_age_sec, _key
    ts = int(time.time()) - 120
    payload = {"fetched_at_ts": ts, "chain": [{"strike": 1.0}]}
    await fake_redis.setex(_key("NIFTY_INDEX"), 900, json.dumps(payload))
    age = await cache_age_sec(fake_redis, "NIFTY_INDEX")
    # Allow some slack for test execution time
    assert age is not None and 100 <= age <= 200


def test_underlying_helpers():
    from services.yug_api.dhan_chain_cache import _underlying_scrip, _underlying_seg
    assert _underlying_scrip("NIFTY") == 13
    assert _underlying_scrip("BANKNIFTY") == 25
    assert _underlying_scrip("SENSEX") == 51
    # All index option chains use the IDX_I segment, not equity segments
    assert _underlying_seg("SENSEX") == "IDX_I"
    assert _underlying_seg("NIFTY") == "IDX_I"
    assert _underlying_seg("BANKNIFTY") == "IDX_I"
