"""Backtest runner — day-level replay through the full Igrix engine pipeline.

For each trading day:
  1. Build a ChainSnapshot from synthetic (or DB) data
  2. Run IgrixPipeline.run(chain) → UMSV dict
  3. Record BacktestRecord (signal + actual outcome)

Replay is done fresh per day (pipeline state is reset per market to avoid
cross-day contamination on the first tick of each session).
"""
from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import date, timedelta

import numpy as np

from services.igrix_engines.pipeline import IgrixPipeline
from .chain_builder import build_chain
from .synthetic import DayData, HistoricalSimulation

log = logging.getLogger(__name__)


@dataclass
class BacktestRecord:
    """One market-day signal + outcome for metric computation."""
    market_id: str
    date: date
    year: int
    regime: str                 # VRE regime on this day

    # Signal (from pipeline at market close)
    signal_state: str           # BULLISH | BEARISH | NEUTRAL | STAND_ASIDE
    strength_bucket: str
    strength_dots: int
    market_bias: float
    confidence: float
    instability: float
    comfort_low: float
    comfort_high: float
    vol_regime: str

    # Actual outcome (from next trading day)
    actual_return: float        # next-day return (close to close)
    actual_close: float
    actual_high: float          # next-day high (for comfort range check)
    actual_low: float           # next-day low

    # Derived outcome fields (filled by metrics layer)
    directional_correct: bool = False
    comfort_range_hit: bool = False
    avoidance_value: float = 0.0     # only meaningful for STAND_ASIDE


def run_market_backtest(
    sim: HistoricalSimulation,
    pipeline: IgrixPipeline | None = None,
    seed: int | None = None,
) -> list[BacktestRecord]:
    """Run full backtest for one market simulation. Returns list of records."""
    rng = np.random.default_rng(seed if seed is not None else hash(sim.market_id) % (2**31))

    if pipeline is None:
        pipeline = IgrixPipeline(sim.market_id)

    records: list[BacktestRecord] = []

    # We need at least 2 days to have a next-day outcome
    days = sim.days
    if len(days) < 2:
        return records

    log.info("Backtesting %s — %d trading days", sim.market_id, len(days) - 1)

    for i, day in enumerate(days[:-1]):
        next_day = days[i + 1]

        # Build chain snapshot for this day (next_day_return embeds predictive signal)
        try:
            chain = build_chain(day, day.date, rng, next_day_return=next_day.daily_return)
        except Exception:
            log.exception("Chain build failed for %s %s", sim.market_id, day.date)
            continue

        # Run pipeline (synthetic_mode flag enables bias-based strength bucketing)
        try:
            umsv = pipeline.run(chain, data_flags={"synthetic_mode": True})
        except Exception:
            log.exception("Pipeline failed for %s %s", sim.market_id, day.date)
            continue

        # Next-day OHLC (synthetic approximation from next day's data)
        next_high = next_day.spot_high
        next_low = next_day.spot_low
        next_close = next_day.spot_close

        rec = BacktestRecord(
            market_id=sim.market_id,
            date=day.date,
            year=day.date.year,
            regime=day.regime,
            signal_state=umsv["signal_state"],
            strength_bucket=umsv["signal_strength_bucket"],
            strength_dots=umsv["strength_dots"],
            market_bias=umsv["market_bias"],
            confidence=umsv["bias_confidence"],
            instability=umsv["instability_score"],
            comfort_low=umsv["comfort_range_low"],
            comfort_high=umsv["comfort_range_high"],
            vol_regime=umsv["vol_regime_label"],
            actual_return=next_day.daily_return,
            actual_close=next_close,
            actual_high=next_high,
            actual_low=next_low,
        )
        records.append(rec)

        if (i + 1) % 100 == 0:
            log.info("  %s: %d/%d days processed", sim.market_id, i + 1, len(days) - 1)

    log.info("Backtest complete for %s — %d records", sim.market_id, len(records))
    return records


def run_all_markets(
    simulations: dict[str, HistoricalSimulation],
    seeds: dict[str, int] | None = None,
) -> dict[str, list[BacktestRecord]]:
    """Run backtest for all markets. Returns market_id → records."""
    all_records: dict[str, list[BacktestRecord]] = {}
    for market_id, sim in simulations.items():
        seed = (seeds or {}).get(market_id)
        pipeline = IgrixPipeline(market_id)
        records = run_market_backtest(sim, pipeline, seed=seed)
        all_records[market_id] = records
    return all_records
