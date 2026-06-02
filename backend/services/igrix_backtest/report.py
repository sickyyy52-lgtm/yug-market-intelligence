"""Report generator — produces the CP06 Production Readiness Report.

Output: formatted text report + JSON dump.
Matches the exact format specified in the CP06 deliverable.
"""
from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Any

from .metrics import AccuracyReport

_PASS = "✓"
_FAIL = "✗"
_GREEN = "\033[92m"
_RED = "\033[91m"
_YELLOW = "\033[93m"
_RESET = "\033[0m"


def generate_report(report: AccuracyReport, output_dir: Path | None = None) -> str:
    """Generate the founder-reviewable Production Readiness Report as a string."""
    lines = []
    add = lines.append

    # ── Header ────────────────────────────────────────────────────────────────
    add("=" * 60)
    add("  Yug Production Readiness Report — 5-Year Backtest")
    add("=" * 60)
    add(f"  Run Date : {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
    add(f"  Period   : {report.period_start}  →  {report.period_end}")
    add(f"  Markets  : {', '.join(report.market_ids)}")
    add(f"  Total Days: {report.total_days:,}")
    add(f"  Mode     : DEGRADED (launch config)")
    add("")

    # ── Headline metrics ──────────────────────────────────────────────────────
    add("═" * 60)
    add("  HEADLINE METRICS  ← must all be GREEN to ship")
    add("═" * 60)
    add(f"  {'Metric':<40} {'Target':>8}  {'Actual':>8}  Status")
    add("  " + "─" * 56)

    def metric_line(label: str, target: str, actual: str, passed: bool) -> str:
        icon = _PASS if passed else _FAIL
        return f"  {label:<40} {target:>8}  {actual:>8}  {icon}"

    add(metric_line(
        "Overall directional accuracy",
        "≥ 60%",
        f"{report.directional_accuracy:.1%}",
        report.headline_pass.get("directional_accuracy", False),
    ))
    add(metric_line(
        "Stand Aside avoidance value",
        "≥ +0.5%",
        f"{report.stand_aside_avoidance:+.2%}",
        report.headline_pass.get("stand_aside_avoidance", False),
    ))
    add(metric_line(
        "Comfort range hit rate",
        "≥ 75%",
        f"{report.comfort_range_hit_rate:.1%}",
        report.headline_pass.get("comfort_range_hit_rate", False),
    ))
    add(metric_line(
        "Strength monotonicity",
        "required",
        "YES" if report.strength_monotonic else "NO",
        report.headline_pass.get("strength_monotonicity", False),
    ))
    add(metric_line(
        "Guardian EW precision",
        "≥ 70%",
        f"{report.guardian_precision:.1%}",
        report.headline_pass.get("guardian_precision", False),
    ))
    add(metric_line(
        "Guardian EW recall (vol events)",
        "≥ 80%",
        f"{report.guardian_recall:.1%}",
        report.headline_pass.get("guardian_recall", False),
    ))
    add(metric_line(
        "False alarm rate per day",
        "≤ 0.5",
        f"{report.false_alarm_rate:.3f}",
        report.headline_pass.get("false_alarm_rate", False),
    ))
    dist = report.signal_distribution
    dist_str = f"B:{dist.get('BULLISH',0):.0%} Be:{dist.get('BEARISH',0):.0%} N:{dist.get('NEUTRAL',0):.0%} SA:{dist.get('STAND_ASIDE',0):.0%}"
    add(metric_line(
        "Signal state distribution sanity",
        "~25% each",
        dist_str,
        report.headline_pass.get("distribution_sanity", False),
    ))
    add("")

    # ── Per-year breakdown ────────────────────────────────────────────────────
    add("═" * 60)
    add("  DETAILED BREAKDOWNS")
    add("═" * 60)
    add("")
    add("  Per-Year Directional Accuracy:")
    add(f"  {'Year':<8} {'Days':>6}  {'Accuracy':>10}  {'Comfort Hit':>12}  {'SA %':>6}")
    add("  " + "─" * 46)
    labels = {2020: "(COVID stress)", 2021: "(bull market)", 2022: "(rate cycle)", 2023: "(choppy)", 2024: "(election)"}
    for year in sorted(report.per_year.keys()):
        yd = report.per_year[year]
        label = labels.get(year, "")
        add(f"  {year}{label:<20} {yd['total_days']:>5}  {yd['directional_accuracy']:>9.1%}  {yd['comfort_hit_rate']:>11.1%}  {yd['stand_aside_pct']:>5.1%}")
    add("")

    # Per-regime
    add("  Per-Regime Directional Accuracy:")
    add(f"  {'Regime':<16} {'Days':>6}  {'Accuracy':>10}  {'Comfort Hit':>12}")
    add("  " + "─" * 48)
    for regime in ["COMPRESSION", "NORMAL", "EXPANSION", "PANIC"]:
        rd = report.per_regime.get(regime, {})
        count = rd.get("count", 0)
        acc = rd.get("directional_accuracy", 0.0)
        comfort = rd.get("comfort_hit_rate", 0.0)
        add(f"  {regime:<16} {count:>6}  {acc:>9.1%}  {comfort:>11.1%}")
    add("")

    # Per-state
    add("  Per-State Performance:")
    add(f"  {'State':<14} {'Days':>5}  {'Accuracy':>9}  {'Avg Correct Ret':>16}  {'Avg Wrong Ret':>14}")
    add("  " + "─" * 62)
    for state in ["BULLISH", "BEARISH", "NEUTRAL", "STAND_ASIDE"]:
        sm = report.per_state.get(state)
        if sm is None:
            continue
        if state == "STAND_ASIDE":
            add(f"  {state:<14} {sm.count:>5}  {'—':>9}  avoidance: {sm.avoidance_value:>+.3%}")
        else:
            add(f"  {state:<14} {sm.count:>5}  {sm.accuracy:>8.1%}  {sm.avg_correct_return:>+15.3%}  {sm.avg_wrong_return:>+13.3%}")
    add("")

    # Strength monotonicity
    if report.strength_bands:
        add("  Strength Band Accuracy (monotonicity check):")
        add(f"  {'Bucket':<14} {'Count':>6}  {'Accuracy':>10}")
        add("  " + "─" * 34)
        for band in report.strength_bands:
            add(f"  {band.bucket:<14} {band.count:>6}  {band.accuracy:>9.1%}")
    add("")

    # ── Gate decision ─────────────────────────────────────────────────────────
    add("═" * 60)
    add("  GATE DECISION")
    add("═" * 60)
    pass_count = sum(1 for v in report.headline_pass.values() if v)
    total_checks = len(report.headline_pass)
    add(f"  Checks passed: {pass_count}/{total_checks}")
    add("")

    if report.all_pass:
        add(f"  {_PASS} PRODUCTION READY — proceed to Checkpoint 07")
    else:
        add(f"  {_FAIL} RECALIBRATION REQUIRED — return to Checkpoint 04")
        add("")
        add("  Specific issues:")
        for issue in report.gate_issues:
            add(f"    • {issue}")
    add("")
    add("  Founder Sign-Off: ____________________ Date: __________")
    add("")
    add("=" * 60)

    text = "\n".join(lines)

    if output_dir:
        output_dir = Path(output_dir)
        output_dir.mkdir(parents=True, exist_ok=True)
        ts = datetime.now().strftime("%Y%m%d_%H%M%S")
        txt_path = output_dir / f"backtest_report_{ts}.txt"
        json_path = output_dir / f"backtest_report_{ts}.json"
        txt_path.write_text(text, encoding="utf-8")
        json_path.write_text(_to_json(report), encoding="utf-8")
        print(f"\n  Report saved → {txt_path}")
        print(f"  JSON data  → {json_path}")

    return text


def _to_json(report: AccuracyReport) -> str:
    data: dict[str, Any] = {
        "market_ids": report.market_ids,
        "period_start": report.period_start,
        "period_end": report.period_end,
        "total_days": report.total_days,
        "headline": {
            "directional_accuracy": round(report.directional_accuracy, 4),
            "stand_aside_avoidance": round(report.stand_aside_avoidance, 4),
            "comfort_range_hit_rate": round(report.comfort_range_hit_rate, 4),
            "strength_monotonic": report.strength_monotonic,
            "guardian_precision": round(report.guardian_precision, 4),
            "guardian_recall": round(report.guardian_recall, 4),
            "false_alarm_rate": round(report.false_alarm_rate, 4),
            "signal_distribution": {k: round(v, 4) for k, v in report.signal_distribution.items()},
        },
        "headline_pass": report.headline_pass,
        "all_pass": report.all_pass,
        "per_year": {str(k): v for k, v in report.per_year.items()},
        "per_regime": report.per_regime,
        "per_state": {
            k: {
                "count": v.count,
                "accuracy": round(v.accuracy, 4),
                "comfort_hit_rate": round(v.comfort_hit_rate, 4),
                "avg_correct_return": round(v.avg_correct_return, 6),
                "avg_wrong_return": round(v.avg_wrong_return, 6),
                "avoidance_value": round(v.avoidance_value, 6),
            }
            for k, v in report.per_state.items()
        },
        "gate_issues": report.gate_issues,
        "run_timestamp": datetime.now().isoformat(),
    }
    return json.dumps(data, indent=2)
