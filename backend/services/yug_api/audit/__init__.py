"""Audit subsystem — append-only log of every stable-signal transition.

Every time the Signal Stability Layer promotes a candidate state to the
displayed state, we write an audit entry: from, to, reason, duration held,
raw upstream state, confidence, instability, market session state.

This is the substrate that makes user complaints debuggable in 30 seconds:

    "I saw Bullish at 9:42, Bearish at 11:14 — was that real or a bug?"
        → curl /api/v1/admin/audit/signals/NIFTY_INDEX/2026-05-18

Storage:
  audit:signal_transitions:{market_id}:{trading_day}  → list of entries (oldest first)

Each entry is immutable once written.  TTL = 90 days; long-term archive
moves to TimescaleDB in a future CP.
"""
from .signal_audit import (
    SignalTransitionAudit,
    configure as configure_audit,
    get_audit,
    record_transition,
)

__all__ = [
    "SignalTransitionAudit",
    "configure_audit",
    "get_audit",
    "record_transition",
]
