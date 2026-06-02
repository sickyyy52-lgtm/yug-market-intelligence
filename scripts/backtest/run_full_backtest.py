#!/usr/bin/env python3
"""CP06 — Full 5-Year Backtest Entry Point.

Usage:
  python scripts/backtest/run_full_backtest.py [--markets NIFTY_INDEX,BANKNIFTY_INDEX,SENSEX_INDEX]

Configuration (from CP06 spec):
  PERIOD: 2020-01-01 → 2024-12-31
  COMPUTE_MODE: DEGRADED
  ENGINES: all 7 + MSE
  DATA SOURCE: synthetic (TimescaleDB when Docker is running)
"""
from __future__ import annotations

import argparse
import logging
import sys
import time
from datetime import date
from pathlib import Path

# Ensure project root is importable
sys.path.insert(0, str(Path(__file__).parent.parent.parent))

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s %(message)s",
)
log = logging.getLogger("backtest")

from backend.services.igrix_backtest.synthetic import generate_simulation
from backend.services.igrix_backtest.runner import run_all_markets
from backend.services.igrix_backtest.metrics import compute_metrics
from backend.services.igrix_backtest.report import generate_report

MARKETS = ["NIFTY_INDEX", "BANKNIFTY_INDEX", "SENSEX_INDEX"]
START_DATE = date(2020, 1, 1)
END_DATE = date(2024, 12, 31)
REPORT_DIR = Path(__file__).parent.parent.parent / "reports" / "backtest"


def main(markets: list[str]) -> int:
    print("\n" + "=" * 60)
    print("  Igrix CP06 — 5-Year Backtest")
    print("  Mode: DEGRADED (synthetic data — mirrors launch config)")
    print("=" * 60 + "\n")

    t0 = time.time()

    # ── Step 1: Generate simulations ──────────────────────────────────────────
    log.info("Generating synthetic market data (%s → %s)", START_DATE, END_DATE)
    simulations = {}
    for market_id in markets:
        log.info("  Simulating %s...", market_id)
        simulations[market_id] = generate_simulation(
            market_id,
            start=START_DATE,
            end=END_DATE,
            seed=42,   # reproducible
        )
        days = len(simulations[market_id].days)
        log.info("  %s: %d trading days generated", market_id, days)

    # ── Step 2: Run pipeline over all market-days ─────────────────────────────
    log.info("\nRunning engine pipeline over historical data...")
    all_records = run_all_markets(simulations, seeds={m: 42 for m in markets})

    total_records = sum(len(r) for r in all_records.values())
    log.info("Total records: %d across %d markets", total_records, len(markets))

    # ── Step 3: Compute metrics ───────────────────────────────────────────────
    log.info("\nComputing accuracy metrics...")
    # Flatten all records across markets
    all_flat = [rec for recs in all_records.values() for rec in recs]
    report = compute_metrics(all_flat, market_ids=markets)

    elapsed = time.time() - t0
    log.info("Backtest completed in %.1f seconds", elapsed)

    # ── Step 4: Generate and print report ────────────────────────────────────
    print()
    text = generate_report(report, output_dir=REPORT_DIR)
    print(text)

    # ── Step 5: Return exit code based on gate decision ───────────────────────
    if report.all_pass:
        log.info("GATE PASSED — proceed to CP07")
        return 0
    else:
        log.warning("GATE FAILED — %d issues to resolve before CP07", len(report.gate_issues))
        return 1


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Run Igrix CP06 5-year backtest")
    parser.add_argument(
        "--markets",
        default=",".join(MARKETS),
        help="Comma-separated market IDs to backtest",
    )
    args = parser.parse_args()
    selected = [m.strip() for m in args.markets.split(",") if m.strip()]
    sys.exit(main(selected))
