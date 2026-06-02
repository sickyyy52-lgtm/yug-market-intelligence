"""Session ID — ownership token attached to every stable signal.

Format:  {trading_day}|{market_id}|{exchange}
Example: 2026-05-18|NIFTY_INDEX|NSE

When a stored signal's session_id doesn't match the *current* session, the
signal is considered stale and must be archived (not mutated in place).
This is the mechanism that prevents Friday's signal from being mutated by
Saturday's writes.
"""
from __future__ import annotations

from datetime import date

from .clock import MarketClock

# NIFTY/BANKNIFTY trade on NSE; SENSEX on BSE
_MARKET_EXCHANGE = {
    "NIFTY_INDEX":     "NSE",
    "BANKNIFTY_INDEX": "NSE",
    "SENSEX_INDEX":    "BSE",
}


def exchange_for(market_id: str) -> str:
    return _MARKET_EXCHANGE.get(market_id, "NSE")


def build_session_id(market_id: str, trading_day: date | None = None) -> str:
    """Build the session_id for a market.  Uses today's trading_day if not given."""
    if trading_day is None:
        trading_day = MarketClock.trading_day() or MarketClock.now_ist().date()
    return f"{trading_day.isoformat()}|{market_id}|{exchange_for(market_id)}"


def parse_session_id(session_id: str) -> tuple[date, str, str]:
    """Parse a session_id back into (trading_day, market_id, exchange).  Raises ValueError if malformed."""
    parts = session_id.split("|")
    if len(parts) != 3:
        raise ValueError(f"Bad session_id format: {session_id!r}")
    return date.fromisoformat(parts[0]), parts[1], parts[2]


def is_same_session(stored_id: str | None, market_id: str) -> bool:
    """Compare a stored session_id against the current session for a market."""
    if not stored_id:
        return False
    try:
        return stored_id == build_session_id(market_id)
    except Exception:
        return False
