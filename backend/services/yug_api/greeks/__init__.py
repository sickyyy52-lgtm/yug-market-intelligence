"""Greeks package — real per-market measurements for the Understanding screen.

CP4 introduces:
  · Black-Scholes Greeks calculator (works with live chains or MBP-derived dev synthesis)
  · IV history tracker (30-day samples → IV Rank percentile)
  · OI concentration tracker (top-3 call/put strikes + day-over-day shift)
  · Provenance labelling (live / as_of_close / synthesized / last_seen_friday)

Public API:
  compute_greeks_snapshot(market_id, spot, *, dev_mode=True) → GreeksSnapshot
  IVHistory(redis)                                            → per-market IV history
  OITracker(redis)                                            → OI concentration store
  describe_provenance(state)                                  → human label
"""
from .calculator import GreeksSnapshot, compute_greeks_snapshot
from .iv_history import IVHistory, configure as configure_iv_history, get_iv_history
from .oi_tracker import OITracker, configure as configure_oi_tracker, get_oi_tracker
from .provenance import DataProvenance, describe_provenance

__all__ = [
    "GreeksSnapshot", "compute_greeks_snapshot",
    "IVHistory", "configure_iv_history", "get_iv_history",
    "OITracker", "configure_oi_tracker", "get_oi_tracker",
    "DataProvenance", "describe_provenance",
]
