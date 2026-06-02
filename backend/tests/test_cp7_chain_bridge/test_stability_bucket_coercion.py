"""Regression: signal_stability._classify_raw must accept both numeric and
string enum forms for signal_strength_bucket.

The engine pipeline writes the enum NAME ("VERY_STRONG"); the dev seeder
writes the integer (5).  Earlier versions did int(...) on the field and
crashed the engine loop every cycle when chain-bridged data flowed in.
"""
from __future__ import annotations

import pytest

from services.yug_api.signal_stability import (
    SignalStabilizer, _coerce_strength_bucket,
)


# ── _coerce_strength_bucket — unit tests ─────────────────────────────────────

@pytest.mark.parametrize("raw,expected", [
    ("VERY_STRONG", 5),
    ("STRONG",      4),
    ("MODERATE",    3),
    ("WEAK",        2),
    ("UNCLEAR",     1),
    (5, 5), (4, 4), (3, 3), (2, 2), (1, 1),
    ("5", 5), ("4", 4),
    (None, 2),
    (0, 1),        # clamped to min
    (10, 5),       # clamped to max
    ("garbage", 2),
])
def test_coerce_handles_all_input_shapes(raw, expected):
    assert _coerce_strength_bucket(raw) == expected


# ── _classify_raw — regression for the actual crash we hit ───────────────────

def test_classify_raw_accepts_string_enum_bucket():
    """Used to crash: ValueError: invalid literal for int() with base 10: 'VERY_STRONG'."""
    umsv = {
        "signal_state": "BULLISH",
        "signal_strength_bucket": "VERY_STRONG",  # ← enum name as string
        "bias_confidence": 0.78,
        "instability_score": 0.12,
    }
    state, bucket = SignalStabilizer._classify_raw(umsv)
    assert bucket == 5
    assert state == "BULLISH"


def test_classify_raw_accepts_integer_bucket_for_seeder_compat():
    umsv = {
        "signal_state": "NEUTRAL",
        "signal_strength_bucket": 3,
        "bias_confidence": 0.62,
        "instability_score": 0.20,
    }
    state, bucket = SignalStabilizer._classify_raw(umsv)
    assert bucket == 3


def test_classify_raw_falls_back_to_strength_dots():
    """When signal_strength_bucket is missing, use strength_dots."""
    umsv = {
        "signal_state": "BULLISH",
        "strength_dots": 4,
        "bias_confidence": 0.70,
        "instability_score": 0.15,
    }
    state, bucket = SignalStabilizer._classify_raw(umsv)
    assert bucket == 4
