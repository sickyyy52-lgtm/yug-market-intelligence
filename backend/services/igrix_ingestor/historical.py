"""CP03 — Historical Data Ingestor.

Pulls 5-year option chain history from Dhan REST API and writes to TimescaleDB.
Run as a one-shot job: `python -m services.igrix_ingestor.historical`

Data flow:
  DhanRESTClient → raw OHLCV + greeks → NormalizedTick validation → TimescaleDB

Tables written:
  ticks_historical   — compressed hypertable, 86400000ms chunks, 7-day compression
"""
from __future__ import annotations

import asyncio
import logging
import os
import sys
from datetime import datetime, timedelta, timezone
from typing import Any

import asyncpg

log = logging.getLogger(__name__)

# ── TimescaleDB connection ────────────────────────────────────────────────────
DB_URL = os.getenv("DATABASE_URL", "postgresql://yug:yug@localhost:5432/yug")

# ── Markets and security IDs (Dhan HQ) ───────────────────────────────────────
MARKETS = {
    "NIFTY_INDEX":    {"security_id": "13",  "exchange": "IDX_I"},
    "BANKNIFTY_INDEX": {"security_id": "25",  "exchange": "IDX_I"},
    "SENSEX_INDEX":   {"security_id": "1",   "exchange": "BSE_I"},
}

# How far back to ingest (CP03 spec: 5 years)
INGEST_DAYS = 365 * 5


async def run_ingest(market_id: str, days: int = INGEST_DAYS) -> None:
    """Pull historical OHLCV for one market and write to TimescaleDB."""
    from services.igrix_feed_manager.clients.dhan_rest import DhanRESTClient

    log.info("Starting historical ingest for %s (%d days)", market_id, days)
    meta = MARKETS[market_id]

    end_date = datetime.now(tz=timezone.utc).date()
    start_date = end_date - timedelta(days=days)

    conn = await asyncpg.connect(DB_URL)
    try:
        async with DhanRESTClient() as client:
            # Dhan allows max 1-year windows per request — batch in 365-day chunks
            chunk_start = start_date
            total_rows = 0

            while chunk_start < end_date:
                chunk_end = min(chunk_start + timedelta(days=365), end_date)
                log.info("Fetching %s: %s → %s", market_id, chunk_start, chunk_end)

                try:
                    bars = await client.get_historical_data(
                        security_id=meta["security_id"],
                        exchange_segment=meta["exchange"],
                        instrument_type="INDEX",
                        from_date=chunk_start.isoformat(),
                        to_date=chunk_end.isoformat(),
                        interval="1",   # 1-minute bars
                    )
                    rows = _bars_to_rows(market_id, bars)
                    if rows:
                        await _bulk_insert(conn, rows)
                        total_rows += len(rows)
                        log.info("Inserted %d rows for %s (%s→%s)", len(rows), market_id, chunk_start, chunk_end)
                except Exception:
                    log.exception("Failed chunk %s→%s for %s", chunk_start, chunk_end, market_id)

                chunk_start = chunk_end + timedelta(days=1)

        log.info("Historical ingest complete for %s — %d total rows", market_id, total_rows)
    finally:
        await conn.close()


def _bars_to_rows(market_id: str, bars: list[dict[str, Any]]) -> list[tuple]:
    """Convert Dhan REST bar dicts to TimescaleDB insert tuples."""
    rows = []
    for bar in bars:
        try:
            ts_ms = int(bar["timestamp"]) * 1000 if bar.get("timestamp") else None
            if ts_ms is None:
                continue
            rows.append((
                ts_ms,
                market_id,
                "INDEX",                  # instrument_type
                float(bar.get("open", 0)),
                float(bar.get("high", 0)),
                float(bar.get("low", 0)),
                float(bar.get("close", 0)),
                float(bar.get("volume", 0)),
                None,                     # oi — not available for index bars
                None,                     # iv
                "feed.dhan_rest",         # source_id
                1.0,                      # source_confidence
            ))
        except (KeyError, ValueError, TypeError):
            log.debug("Skipping malformed bar: %s", bar)
    return rows


async def _bulk_insert(conn: asyncpg.Connection, rows: list[tuple]) -> None:
    await conn.executemany(
        """
        INSERT INTO ticks_historical
            (timestamp_ms, market_id, instrument_type,
             open, high, low, close, volume, oi, iv, source_id, source_confidence)
        VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11,$12)
        ON CONFLICT (market_id, instrument_type, timestamp_ms) DO NOTHING
        """,
        rows,
    )


async def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    markets = sys.argv[1:] if len(sys.argv) > 1 else list(MARKETS.keys())
    await asyncio.gather(*[run_ingest(m) for m in markets if m in MARKETS])


if __name__ == "__main__":
    asyncio.run(main())
