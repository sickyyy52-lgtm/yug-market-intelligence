"""
CP6 — Binary packet parser tests.

Verifies that Dhan binary wire frames are correctly decoded into
NormalizedTick objects without any real WebSocket connection.
"""
from __future__ import annotations

import pytest

from services.yug_api.feed_consumer import parse_dhan_message
from .conftest import build_full_quote_packet, build_ticker_packet


# ── Response code 15 — full quote ────────────────────────────────────────────

def test_full_quote_nifty_returns_tick():
    pkt = build_full_quote_packet(seg=1, sec="13", ltp=24_000.0, volume=500, oi=200)
    tick = parse_dhan_message(pkt)
    assert tick is not None
    assert tick.market_id == "NIFTY_INDEX"
    assert tick.ltp == pytest.approx(24_000.0)
    assert tick.volume == 500
    assert tick.oi == 200


def test_full_quote_banknifty_returns_tick():
    pkt = build_full_quote_packet(seg=1, sec="25", ltp=52_000.0)
    tick = parse_dhan_message(pkt)
    assert tick is not None
    assert tick.market_id == "BANKNIFTY_INDEX"
    assert tick.ltp == pytest.approx(52_000.0)


def test_full_quote_sensex_via_bse_seg_returns_tick():
    pkt = build_full_quote_packet(seg=7, sec="1", ltp=80_000.0)
    tick = parse_dhan_message(pkt)
    assert tick is not None
    assert tick.market_id == "SENSEX_INDEX"


def test_full_quote_nifty_via_fo_segment_returns_tick():
    """Segment 2 + SecurityId 13 is also NIFTY (NSE F&O segment)."""
    pkt = build_full_quote_packet(seg=2, sec="13", ltp=24_100.0)
    tick = parse_dhan_message(pkt)
    assert tick is not None
    assert tick.market_id == "NIFTY_INDEX"


def test_full_quote_short_packet_returns_none():
    """Packet shorter than minimum layout → None."""
    short = build_full_quote_packet(seg=1, sec="13", ltp=24_000.0)[:30]
    assert parse_dhan_message(short) is None


def test_full_quote_unknown_segment_returns_none():
    """Unknown (segment, security_id) combination → None."""
    pkt = build_full_quote_packet(seg=99, sec="99", ltp=24_000.0)
    assert parse_dhan_message(pkt) is None


# ── Response code 2 — LTP-only ticker ────────────────────────────────────────

def test_ticker_nifty_returns_tick():
    pkt = build_ticker_packet(seg=1, sec="13", ltp=24_050.0)
    tick = parse_dhan_message(pkt)
    assert tick is not None
    assert tick.market_id == "NIFTY_INDEX"
    assert tick.ltp == pytest.approx(24_050.0)
    assert tick.source_confidence == pytest.approx(0.9)


def test_ticker_short_packet_returns_none():
    short = build_ticker_packet(seg=1, sec="13", ltp=24_000.0)[:10]
    assert parse_dhan_message(short) is None


# ── Non-data frames ───────────────────────────────────────────────────────────

def test_json_string_returns_none():
    """JSON control messages (subscription ack, heartbeat) → None."""
    assert parse_dhan_message('{"type": "heartbeat"}') is None


def test_unknown_response_code_returns_none():
    """Unknown response code → None (not a supported data frame)."""
    pkt = bytearray(69)
    pkt[0] = 42  # unsupported
    assert parse_dhan_message(bytes(pkt)) is None


def test_very_short_bytes_returns_none():
    """Fewer than 8 bytes → None."""
    assert parse_dhan_message(b"\x0f\x00") is None
