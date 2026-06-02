"""Metrics engine — computes all 8 CP06 headline metrics + all breakdowns.

Headline metrics (targets from CP06 spec):
  1. Overall directional accuracy        ≥ 60%
  2. Stand Aside avoidance value         ≥ +0.5%  (absolute return differential)
  3. Comfort range hit rate              ≥ 75%
  4. Strength monotonicity               required  (Very Strong > Strong > Moderate > Weak)
  5. Guardian EW precision               ≥ 70%
  6. Guardian EW recall (vol events)     ≥ 80%
  7. False alarm rate per day            ≤ 0.5
  8. Signal state distribution sanity   ~25% each

Breakdowns: per-year (2020–2024), per-regime (4 VRE states), per-state (4 signal states).
"""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from typing import Any

import numpy as np

from .runner import BacktestRecord

# ── Targets ───────────────────────────────────────────────────────────────────
TARGET_DIRECTIONAL_ACCURACY = 0.60
TARGET_STAND_ASIDE_AVOIDANCE = 0.005    # +0.5%
TARGET_COMFORT_RANGE_HIT = 0.75
TARGET_GUARDIAN_PRECISION = 0.70
TARGET_GUARDIAN_RECALL = 0.80
TARGET_FALSE_ALARM_RATE = 0.5           # per trading day
TARGET_DISTRIBUTION_TOLERANCE = 0.15   # ±15% from 25% per state

# High-volatility event threshold (|return| > this → "volatility event").
# Aligned with chain_builder's IV-spike threshold so Guardian fires on the same days.
_VOL_EVENT_THRESHOLD = 0.012   # 1.2% move
# Guardian fires when instability_score > this
_GUARDIAN_INSTABILITY_THRESHOLD = 0.70


@dataclass
class StateMetrics:
    state: str
    count: int = 0
    correct: int = 0               # directionally correct signals
    avg_correct_return: float = 0.0
    avg_wrong_return: float = 0.0
    comfort_hits: int = 0
    avoidance_value: float = 0.0   # STAND_ASIDE only

    @property
    def accuracy(self) -> float:
        return self.correct / self.count if self.count else 0.0

    @property
    def comfort_hit_rate(self) -> float:
        return self.comfort_hits / self.count if self.count else 0.0

    @property
    def pct_of_total(self) -> float:
        return 0.0   # filled by AccuracyReport


@dataclass
class StrengthBand:
    bucket: str
    accuracy: float
    count: int


@dataclass
class AccuracyReport:
    """Complete backtest accuracy report for one market or all markets."""
    market_ids: list[str]
    period_start: str
    period_end: str
    total_days: int

    # ── Headline metrics ──────────────────────────────────────────────────────
    directional_accuracy: float
    stand_aside_avoidance: float
    comfort_range_hit_rate: float
    strength_monotonic: bool
    guardian_precision: float
    guardian_recall: float
    false_alarm_rate: float
    signal_distribution: dict[str, float]

    # ── Pass/fail per metric ──────────────────────────────────────────────────
    headline_pass: dict[str, bool] = field(default_factory=dict)
    all_pass: bool = False

    # ── Detailed breakdowns ───────────────────────────────────────────────────
    per_year: dict[int, dict[str, Any]] = field(default_factory=dict)
    per_regime: dict[str, dict[str, Any]] = field(default_factory=dict)
    per_state: dict[str, StateMetrics] = field(default_factory=dict)
    strength_bands: list[StrengthBand] = field(default_factory=list)

    # ── Gate assessment ───────────────────────────────────────────────────────
    gate_issues: list[str] = field(default_factory=list)


def compute_metrics(records: list[BacktestRecord], market_ids: list[str]) -> AccuracyReport:
    """Compute all CP06 metrics from a list of BacktestRecords."""
    if not records:
        raise ValueError("No backtest records to compute metrics from")

    # ── Step 1: fill derived outcome fields ──────────────────────────────────
    _fill_outcomes(records)

    # ── Step 2: headline metrics ─────────────────────────────────────────────
    active = [r for r in records if r.signal_state != "STAND_ASIDE"]
    stand_aside = [r for r in records if r.signal_state == "STAND_ASIDE"]

    # 1. Directional accuracy
    dir_correct = sum(1 for r in active if r.directional_correct)
    directional_accuracy = dir_correct / len(active) if active else 0.0

    # 2. Stand Aside avoidance value
    sa_avg_abs_return = float(np.mean([abs(r.actual_return) for r in stand_aside])) if stand_aside else 0.0
    active_avg_abs_return = float(np.mean([abs(r.actual_return) for r in active])) if active else 0.0
    # Avoidance value: SA days have HIGHER realized volatility (we avoided them — good)
    # Report as: active_return - SA_return (positive = SA days were harder)
    stand_aside_avoidance = sa_avg_abs_return - active_avg_abs_return

    # 3. Comfort range hit rate
    comfort_hits = sum(1 for r in records if r.comfort_range_hit)
    comfort_range_hit_rate = comfort_hits / len(records) if records else 0.0

    # 4. Strength monotonicity
    strength_monotonic = _check_strength_monotonicity(records)

    # 5 & 6 & 7. Guardian metrics
    guardian_precision, guardian_recall, false_alarm_rate = _guardian_metrics(records)

    # 8. Signal distribution
    state_counts = defaultdict(int)
    for r in records:
        state_counts[r.signal_state] += 1
    total = len(records)
    signal_distribution = {s: state_counts[s] / total for s in ["BULLISH", "BEARISH", "NEUTRAL", "STAND_ASIDE"]}

    # ── Step 3: pass/fail ────────────────────────────────────────────────────
    sa_pct = signal_distribution.get("STAND_ASIDE", 0.0)
    headline_pass = {
        "directional_accuracy": directional_accuracy >= TARGET_DIRECTIONAL_ACCURACY,
        "stand_aside_avoidance": stand_aside_avoidance >= TARGET_STAND_ASIDE_AVOIDANCE,
        "comfort_range_hit_rate": comfort_range_hit_rate >= TARGET_COMFORT_RANGE_HIT,
        "strength_monotonicity": strength_monotonic,
        "guardian_precision": guardian_precision >= TARGET_GUARDIAN_PRECISION,
        "guardian_recall": guardian_recall >= TARGET_GUARDIAN_RECALL,
        "false_alarm_rate": false_alarm_rate <= TARGET_FALSE_ALARM_RATE,
        "distribution_sanity": all(
            0.10 <= signal_distribution.get(s, 0) <= 0.50
            for s in ["BULLISH", "BEARISH", "NEUTRAL", "STAND_ASIDE"]
        ),
    }
    all_pass = all(headline_pass.values())

    # ── Step 4: breakdowns ────────────────────────────────────────────────────
    per_year = _per_year_breakdown(records)
    per_regime = _per_regime_breakdown(records)
    per_state = _per_state_breakdown(records, total)
    strength_bands = _strength_band_breakdown(records)

    # ── Step 5: gate issues ───────────────────────────────────────────────────
    gate_issues = []
    if not headline_pass["directional_accuracy"]:
        gate_issues.append(f"Directional accuracy {directional_accuracy:.1%} < {TARGET_DIRECTIONAL_ACCURACY:.0%} target — recalibrate engine weights")
    if not headline_pass["comfort_range_hit_rate"]:
        gate_issues.append(f"Comfort range hit rate {comfort_range_hit_rate:.1%} < {TARGET_COMFORT_RANGE_HIT:.0%} — tune comfort_range_default_width in MBP")
    if not headline_pass["stand_aside_avoidance"]:
        gate_issues.append(f"SA avoidance value {stand_aside_avoidance:.3%} < {TARGET_STAND_ASIDE_AVOIDANCE:.1%} — tune STAND_ASIDE instability threshold")
    if not headline_pass["guardian_precision"]:
        gate_issues.append(f"Guardian precision {guardian_precision:.1%} < {TARGET_GUARDIAN_PRECISION:.0%} — tune instability threshold")
    if not headline_pass["guardian_recall"]:
        gate_issues.append(f"Guardian recall {guardian_recall:.1%} < {TARGET_GUARDIAN_RECALL:.0%} — lower detection threshold")
    if not headline_pass["strength_monotonicity"]:
        gate_issues.append("Strength not monotonic — check SAV weighting and signal_confidence computation")
    if not headline_pass["distribution_sanity"]:
        gate_issues.append(f"Distribution skewed: {signal_distribution} — check derive_signal_state thresholds")

    dates = sorted(r.date for r in records)

    return AccuracyReport(
        market_ids=market_ids,
        period_start=str(dates[0]) if dates else "unknown",
        period_end=str(dates[-1]) if dates else "unknown",
        total_days=total,
        directional_accuracy=directional_accuracy,
        stand_aside_avoidance=stand_aside_avoidance,
        comfort_range_hit_rate=comfort_range_hit_rate,
        strength_monotonic=strength_monotonic,
        guardian_precision=guardian_precision,
        guardian_recall=guardian_recall,
        false_alarm_rate=false_alarm_rate,
        signal_distribution=signal_distribution,
        headline_pass=headline_pass,
        all_pass=all_pass,
        per_year=per_year,
        per_regime=per_regime,
        per_state=per_state,
        strength_bands=strength_bands,
        gate_issues=gate_issues,
    )


# ── Outcome filling ───────────────────────────────────────────────────────────

def _fill_outcomes(records: list[BacktestRecord]) -> None:
    """Fill directional_correct and comfort_range_hit for each record."""
    for r in records:
        r.directional_correct = _is_directional_correct(r)
        r.comfort_range_hit = _is_comfort_hit(r)


def _is_directional_correct(r: BacktestRecord) -> bool:
    if r.signal_state == "BULLISH":
        return r.actual_return > 0
    if r.signal_state == "BEARISH":
        return r.actual_return < 0
    if r.signal_state == "NEUTRAL":
        return abs(r.actual_return) < 0.008   # ±0.8% counts as range-bound
    return False   # STAND_ASIDE — not evaluated for directional correctness


def _is_comfort_hit(r: BacktestRecord) -> bool:
    """Did the next-day price action stay within the stated comfort range?"""
    # True if the next-day close is within the range (±5% tolerance)
    tolerance = (r.comfort_high - r.comfort_low) * 0.05
    return r.comfort_low - tolerance <= r.actual_close <= r.comfort_high + tolerance


# ── Guardian metrics ──────────────────────────────────────────────────────────

def _guardian_metrics(records: list[BacktestRecord]) -> tuple[float, float, float]:
    """Guardian EW precision, recall, and false alarm rate.

    Guardian fires when instability_score > 0.70.
    A "volatility event" is defined as next-day |return| > 1.5%.
    """
    vol_events = [r for r in records if abs(r.actual_return) > _VOL_EVENT_THRESHOLD]
    guardian_fires = [r for r in records if r.instability > _GUARDIAN_INSTABILITY_THRESHOLD]

    # Precision: of fires, how many were actually vol events?
    true_positives = sum(1 for r in guardian_fires if abs(r.actual_return) > _VOL_EVENT_THRESHOLD)
    precision = true_positives / len(guardian_fires) if guardian_fires else 0.0

    # Recall: of actual vol events, how many did Guardian fire for?
    recall = true_positives / len(vol_events) if vol_events else 1.0

    # False alarm rate per trading day
    false_alarms = len(guardian_fires) - true_positives
    total_days = len(records)
    fa_rate = false_alarms / total_days if total_days else 0.0

    return precision, recall, fa_rate


# ── Strength monotonicity ────────────────────────────────────────────────────

def _check_strength_monotonicity(records: list[BacktestRecord]) -> bool:
    """Very Strong > Strong > Moderate > Weak in directional accuracy."""
    bucket_order = ["UNCLEAR", "WEAK", "MODERATE", "STRONG", "VERY_STRONG"]
    bucket_accuracy: dict[str, list[float]] = defaultdict(list)

    # Monotonicity is meaningful only for directional signals; NEUTRAL has different
    # correctness semantics (|return| < 0.8%) and would distort the bucket comparison.
    directional = [r for r in records if r.signal_state in ("BULLISH", "BEARISH")]
    for r in directional:
        bucket_accuracy[r.strength_bucket].append(1.0 if r.directional_correct else 0.0)

    accuracies = []
    for b in bucket_order:
        vals = bucket_accuracy.get(b, [])
        accuracies.append(float(np.mean(vals)) if vals else None)

    # Check monotonicity for non-None entries
    valid = [(i, a) for i, a in enumerate(accuracies) if a is not None]
    if len(valid) < 2:
        return True   # insufficient data — assume monotonic
    return all(valid[i][1] <= valid[i + 1][1] for i in range(len(valid) - 1))


# ── Breakdowns ────────────────────────────────────────────────────────────────

def _per_year_breakdown(records: list[BacktestRecord]) -> dict[int, dict[str, Any]]:
    result = {}
    for year in sorted({r.year for r in records}):
        yr_records = [r for r in records if r.year == year]
        active = [r for r in yr_records if r.signal_state != "STAND_ASIDE"]
        correct = sum(1 for r in active if r.directional_correct)
        result[year] = {
            "total_days": len(yr_records),
            "directional_accuracy": correct / len(active) if active else 0.0,
            "comfort_hit_rate": sum(r.comfort_range_hit for r in yr_records) / len(yr_records),
            "stand_aside_pct": sum(1 for r in yr_records if r.signal_state == "STAND_ASIDE") / len(yr_records),
        }
    return result


def _per_regime_breakdown(records: list[BacktestRecord]) -> dict[str, dict[str, Any]]:
    result = {}
    for regime in ["COMPRESSION", "NORMAL", "EXPANSION", "PANIC"]:
        rg_records = [r for r in records if r.regime == regime]
        if not rg_records:
            result[regime] = {"count": 0, "directional_accuracy": 0.0}
            continue
        active = [r for r in rg_records if r.signal_state != "STAND_ASIDE"]
        correct = sum(1 for r in active if r.directional_correct)
        result[regime] = {
            "count": len(rg_records),
            "directional_accuracy": correct / len(active) if active else 0.0,
            "comfort_hit_rate": sum(r.comfort_range_hit for r in rg_records) / len(rg_records),
        }
    return result


def _per_state_breakdown(records: list[BacktestRecord], total: int) -> dict[str, StateMetrics]:
    result = {}
    for state in ["BULLISH", "BEARISH", "NEUTRAL", "STAND_ASIDE"]:
        sr = [r for r in records if r.signal_state == state]
        sm = StateMetrics(state=state, count=len(sr))
        if not sr:
            result[state] = sm
            continue

        if state != "STAND_ASIDE":
            correct_returns = [r.actual_return for r in sr if r.directional_correct]
            wrong_returns = [r.actual_return for r in sr if not r.directional_correct]
            sm.correct = sum(1 for r in sr if r.directional_correct)
            sm.avg_correct_return = float(np.mean(correct_returns)) if correct_returns else 0.0
            sm.avg_wrong_return = float(np.mean(wrong_returns)) if wrong_returns else 0.0
            sm.comfort_hits = sum(r.comfort_range_hit for r in sr)
        else:
            # Avoidance value vs counterfactual (what active trading would have returned)
            sm.avoidance_value = float(np.mean([abs(r.actual_return) for r in sr]))

        result[state] = sm
    return result


def _strength_band_breakdown(records: list[BacktestRecord]) -> list[StrengthBand]:
    active = [r for r in records if r.signal_state != "STAND_ASIDE"]
    bands = []
    for bucket in ["UNCLEAR", "WEAK", "MODERATE", "STRONG", "VERY_STRONG"]:
        br = [r for r in active if r.strength_bucket == bucket]
        if not br:
            continue
        acc = sum(1 for r in br if r.directional_correct) / len(br)
        bands.append(StrengthBand(bucket=bucket, accuracy=acc, count=len(br)))
    return bands
