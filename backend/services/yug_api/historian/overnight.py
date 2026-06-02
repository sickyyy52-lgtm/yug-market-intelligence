"""Overnight cues fetcher — free Yahoo Finance JSON endpoints.

Pulled twice a day (23:00 IST and 07:30 IST) for the morning Brief.

We grab:
  S&P 500 (^GSPC), Nasdaq (^IXIC), Dow Jones (^DJI),
  WTI Crude (CL=F), USD/INR (INR=X)

The endpoint is `query1.finance.yahoo.com/v8/finance/chart/{symbol}` — no
API key, no auth.  Reasonable for beta scale; revisit for >10k users.

Iron rule: if a feed fails, we do NOT invent numbers.  We omit the value
and the Brief shows "Overnight cues unavailable" honestly.
"""
from __future__ import annotations

import logging
from typing import Any

import httpx

log = logging.getLogger(__name__)


SYMBOLS = [
    # (yahoo_symbol, display_label, optional_note)
    ("^GSPC",  "S&P 500",  None),
    ("^IXIC",  "Nasdaq",   None),
    ("^DJI",   "Dow Jones", None),
    ("CL=F",   "Crude (WTI)", "barrel"),
    ("INR=X",  "USD/INR",  None),
]

_BASE = "https://query1.finance.yahoo.com/v8/finance/chart"
_TIMEOUT = 8.0


async def fetch_overnight_cues(symbols: list[tuple[str, str, str | None]] | None = None) -> list[dict[str, Any]]:
    """Fetch overnight closes.  Returns a list of {label, value, note?} dicts.

    Always returns the labels the user expects, with `value="unavailable"`
    when a feed fails.  Never invents numbers.
    """
    sym_list = symbols if symbols is not None else SYMBOLS
    results: list[dict[str, Any]] = []

    async with httpx.AsyncClient(timeout=_TIMEOUT,
                                 headers={"User-Agent": "Yug/1.0"}) as client:
        for yahoo_sym, label, note in sym_list:
            try:
                pct, note_extra = await _fetch_one(client, yahoo_sym)
                results.append({
                    "label": label,
                    "value": _format_pct(pct),
                    "note":  note or note_extra,
                })
            except Exception as e:
                log.warning("overnight: %s fetch failed: %s", label, e)
                results.append({
                    "label": label,
                    "value": "unavailable",
                    "note":  None,
                })

    return results


async def _fetch_one(client: httpx.AsyncClient, symbol: str) -> tuple[float, str | None]:
    """Fetch latest close % change for a symbol from Yahoo Finance.

    Returns (pct_change, optional_note). Raises on any failure.
    """
    url = f"{_BASE}/{symbol}"
    r = await client.get(url, params={"interval": "1d", "range": "5d"})
    r.raise_for_status()
    data = r.json()
    result = (data.get("chart", {}).get("result") or [None])[0]
    if not result:
        raise ValueError("empty result")

    meta = result.get("meta", {})
    regular = meta.get("regularMarketPrice")
    previous = meta.get("chartPreviousClose") or meta.get("previousClose")
    if regular is None or previous is None or not previous:
        raise ValueError("missing price fields")

    pct = (regular - previous) / previous * 100
    return pct, None


def _format_pct(pct: float) -> str:
    sign = "+" if pct >= 0 else ""
    return f"{sign}{pct:.2f}%"
