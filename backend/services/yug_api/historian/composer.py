"""Composer — turns DayRecord/WeekRecord into the human-readable brief.

This module is template-driven (no LLMs, no hallucination risk).  Every prose
fragment is derived deterministically from numeric inputs, so the output is
verifiable and never invents numbers.

Output shape matches the Brief screen's expected envelope.
"""
from __future__ import annotations

import logging
from datetime import date, datetime, timedelta
from typing import Any

from .models import MarketDaySummary, MarketWeekSummary

log = logging.getLogger(__name__)


# ─────────────────────────────────────────────────────────────────────────────
# Day-level prose (3–5 sentences)
# ─────────────────────────────────────────────────────────────────────────────

def compose_day_story(markets: dict[str, MarketDaySummary],
                      moments: list[dict[str, Any]]) -> list[str]:
    """Return a list of 3-5 sentences describing the day."""
    if not markets:
        return ["Markets had a quiet day with no significant moves recorded."]

    nifty = markets.get("NIFTY_INDEX")
    bn = markets.get("BANKNIFTY_INDEX")
    sx = markets.get("SENSEX_INDEX")
    sentences: list[str] = []

    # Sentence 1 — the headline of the day
    if nifty:
        if nifty.change_pct > 0.3:
            sentences.append("Markets opened firm and built on early gains through the session.")
        elif nifty.change_pct < -0.3:
            sentences.append("Markets opened weak; selling pressure built as the session wore on.")
        else:
            sentences.append("Markets traded in a narrow range with no decisive directional push.")

    # Sentence 2 — leader / laggard
    if bn and nifty:
        if abs(bn.change_pct - nifty.change_pct) > 0.4:
            leader = "Bank Nifty" if bn.change_pct > nifty.change_pct else "Nifty"
            sentences.append(
                f"{leader} led the session — divergence between Bank Nifty "
                f"({bn.change_pct:+.2f}%) and Nifty ({nifty.change_pct:+.2f}%) was visible."
            )
        else:
            sentences.append(
                f"Bank Nifty and Nifty moved together "
                f"({bn.change_pct:+.2f}% vs {nifty.change_pct:+.2f}%)."
            )

    # Sentence 3 — outcomes vs Yug
    held_count = sum(1 for m in markets.values() if m.outcome == "held")
    if held_count == len(markets) and held_count > 0:
        sentences.append("Yug's read was on track across all markets today.")
    elif held_count == 0:
        sentences.append("The day didn't unfold the way Yug called it — a reminder that signals are guides, not guarantees.")
    elif held_count > 0:
        sentences.append(f"Yug held the read on {held_count} of {len(markets)} markets today.")

    # Sentence 4 — close character
    if sx and sx.close_price:
        if sx.close_price >= sx.morning_comfort_high:
            sentences.append("Sensex closed above the morning comfort range — a sign of buyer follow-through.")
        elif sx.close_price <= sx.morning_comfort_low:
            sentences.append("Sensex closed below the morning comfort range — sellers held the upper hand into close.")

    return sentences[:5]


# ─────────────────────────────────────────────────────────────────────────────
# Week-level prose
# ─────────────────────────────────────────────────────────────────────────────

def compose_week_story(markets: dict[str, MarketWeekSummary]) -> list[str]:
    """3-5 sentence weekly recap."""
    if not markets:
        return ["This week marks Yug's debut — full recaps begin next week."]

    nifty = markets.get("NIFTY_INDEX")
    bn = markets.get("BANKNIFTY_INDEX")
    sentences: list[str] = []

    if nifty:
        if nifty.change_pct_week > 1.0:
            sentences.append(f"Nifty had a strong week — closed {nifty.change_pct_week:+.2f}%.")
        elif nifty.change_pct_week < -1.0:
            sentences.append(f"Nifty lost ground this week — closed {nifty.change_pct_week:+.2f}%.")
        else:
            sentences.append(f"Nifty had a measured week ({nifty.change_pct_week:+.2f}%).")

    if bn and nifty:
        if bn.change_pct_week > nifty.change_pct_week + 0.5:
            sentences.append(f"Bank Nifty led the move ({bn.change_pct_week:+.2f}%).")
        elif bn.change_pct_week < nifty.change_pct_week - 0.5:
            sentences.append(f"Bank Nifty lagged Nifty this week ({bn.change_pct_week:+.2f}%).")

    # Accuracy this week
    total_days = sum(len(m.daily_states) for m in markets.values())
    held_total = sum(m.held_count for m in markets.values())
    if total_days >= 3:
        if held_total / total_days >= 0.6:
            sentences.append(f"Yug's read held on {held_total} of {total_days} market-days — a good week for the system.")
        elif held_total / total_days >= 0.3:
            sentences.append(f"Yug held the read on {held_total} of {total_days} market-days — a mixed week.")
        else:
            sentences.append(f"Yug's read held only on {held_total} of {total_days} market-days — the system underperformed this week.")

    sentences.append("Trade what you can. Skip what you can't read.")
    return sentences[:5]


# ─────────────────────────────────────────────────────────────────────────────
# Brief envelope assembly (what /brief endpoint returns)
# ─────────────────────────────────────────────────────────────────────────────

def compose_daily_brief(
    yesterday_record: dict | None,
    today_state_per_market: dict[str, str],
    overnight_cues: list[dict] | None,
    today_date_label: str,
    greeting: str,
    session_label: str,
) -> dict:
    """Build the weekday morning Brief.

    If yesterday_record is None (first day with Yug, or data unavailable),
    we say so honestly instead of inventing yesterday.
    """
    if yesterday_record is None:
        return _first_run_brief(today_date_label, greeting, session_label,
                                today_state_per_market, overnight_cues)

    y = yesterday_record
    closes = []
    for market_id, summary in y["markets"].items():
        closes.append({
            "market": summary.get("display_name", market_id),
            "close": summary["close_price"],
            "change_pct": summary["change_pct"],
        })

    # Yug's overall read-vs-reality for the prior day (mode across markets)
    outcomes = [s["outcome"] for s in y["markets"].values()]
    overall_outcome = max(set(outcomes), key=outcomes.count) if outcomes else "matched"
    overall_label = {
        "held":         "the read held",
        "matched":      "matched the range",
        "missed":       "the read missed",
        "chop_avoided": "chop was avoided — sit-out was right",
    }.get(overall_outcome, "mixed")

    # Today setup — derived from today's stable states
    today_states = list(today_state_per_market.values())
    today_headline = _today_headline_from_states(today_states)

    return {
        "greeting":      greeting,
        "date_label":    today_date_label,
        "session_label": session_label,
        "data_freshness": "live",

        "yesterday": {
            "date_label":  y["weekday_name"] + ", " + _humanize_date(y["trading_day"]),
            "closes":      closes,
            "story":       y.get("composed_story", []),
            "moments":     y.get("moments", [])[:5],
            "yug_read_vs_reality": {
                "yug_read": _dominant_state(y["markets"]),
                "outcome":  overall_outcome,
                "summary":  _outcome_summary(overall_outcome, y["markets"]),
            },
        },

        "while_you_slept": overnight_cues
            if overnight_cues else [
                {"label": "Overnight cues", "value": "unavailable",
                 "note":  "Yug couldn't fetch overnight data — feed may be down."},
            ],

        "today_setup": {
            "headline":        today_headline,
            "summary":         _today_summary_from_states(today_states),
            "first_read_label": "Yug's first read appears at 9:15 AM IST.",
            "calendar": [
                {"time": "09:15 AM", "event": "Market open",   "impact": "Regular session"},
                {"time": "03:30 PM", "event": "Standard close", "impact": "Daily settlement"},
            ],
        },

        "mode": "weekday",
        "captured_at_ts": y.get("captured_at_ts", 0),
    }


def compose_weekend_brief(
    week_record: dict | None,
    today_date_label: str,
    greeting: str,
    next_open_label: str | None,
) -> dict:
    """The weekend Brief — fed from WeekRecord."""
    if week_record is None or not week_record.get("markets"):
        return {
            "greeting": greeting,
            "date_label": today_date_label,
            "session_label": "Markets closed for the weekend",
            "mode": "weekend",
            "data_freshness": "unavailable",
            "message": "Yug is still gathering its first week of data. Full weekly recaps begin next weekend.",
            "next_open_label": next_open_label,
        }

    # Build a per-market table
    week_table = []
    for market_id, summary in week_record["markets"].items():
        week_table.append({
            "market":       summary.get("display_name", market_id),
            "open_monday":  summary["open_monday"],
            "close_friday": summary["close_friday"],
            "high_week":    summary["high_week"],
            "low_week":     summary["low_week"],
            "change_pct":   summary["change_pct_week"],
            "held_days":    summary["held_count"],
            "missed_days":  summary["missed_count"],
            "total_days":   len(summary["daily_states"]),
        })

    return {
        "greeting":     greeting,
        "date_label":   today_date_label,
        "session_label": "Markets closed for the weekend",
        "mode":          "weekend",
        "data_freshness": "frozen",
        "next_open_label": next_open_label,

        "week": {
            "week_start": week_record["week_start"],
            "week_end":   week_record["week_end"],
            "table":      week_table,
            "story":      week_record.get("composed_story", []),
            "moments":    week_record.get("moments_of_week", []),
        },

        "next_week_calendar": week_record.get("next_week_calendar", []),
        "captured_at_ts":     week_record.get("captured_at_ts", 0),
    }


# ─────────────────────────────────────────────────────────────────────────────
# Helpers
# ─────────────────────────────────────────────────────────────────────────────

def _humanize_date(iso: str) -> str:
    try:
        d = date.fromisoformat(iso)
        return d.strftime("%-d %B")
    except Exception:
        return iso


def _dominant_state(markets: dict) -> str:
    """Most common signal state across markets."""
    states = [m.get("final_signal_state", "NEUTRAL") for m in markets.values()]
    return max(set(states), key=states.count) if states else "NEUTRAL"


def _outcome_summary(outcome: str, markets: dict) -> str:
    nm_count = len(markets)
    if outcome == "held":
        return f"Yug's read aligned with where the day landed across {nm_count} markets."
    if outcome == "missed":
        return "Yesterday didn't unfold the way Yug called it — a reminder no signal is perfect."
    if outcome == "chop_avoided":
        return "Yug suggested sitting out, and the day was indeed choppy — a win for patience."
    return "Yug's read sat near neutral; the day moved through it without drama."


def _today_headline_from_states(states: list[str]) -> str:
    if not states:
        return "A measured open is likely today."
    # Most common state
    s = max(set(states), key=states.count)
    return {
        "BULLISH":     "Today leans up — Yug expects a constructive session.",
        "BEARISH":     "Today leans down — Yug expects sellers to press.",
        "NEUTRAL":     "Today looks range-bound — patient day expected.",
        "STAND_ASIDE": "Mixed signals today — Yug suggests caution.",
        "CALIBRATING": "Yug is calibrating — first live read after 9:30 AM.",
    }.get(s, "A measured day is likely.")


def _today_summary_from_states(states: list[str]) -> str:
    if not states:
        return "Let the morning develop before forming a view."
    if all(s == "STAND_ASIDE" for s in states):
        return "All three markets are sending mixed signals — sit out is the high-fit play."
    if all(s == states[0] for s in states):
        return "All markets aligned on the same read today — a higher-conviction setup."
    return "Markets are reading differently today — pick your spot per index."


def _first_run_brief(today_date_label: str, greeting: str, session_label: str,
                     today_states: dict[str, str], overnight_cues) -> dict:
    """Returned when no DayRecord exists yet."""
    return {
        "greeting":      greeting,
        "date_label":    today_date_label,
        "session_label": session_label,
        "data_freshness": "first_day",
        "mode":          "weekday",
        "yesterday": None,
        "first_run_message":
            "This is Yug's first session with you — yesterday's recap will appear from tomorrow.",
        "while_you_slept": overnight_cues if overnight_cues else [],
        "today_setup": {
            "headline": _today_headline_from_states(list(today_states.values())),
            "summary":  _today_summary_from_states(list(today_states.values())),
            "first_read_label": "Yug's first read appears at 9:15 AM IST.",
            "calendar": [
                {"time": "09:15 AM", "event": "Market open",   "impact": "Regular session"},
                {"time": "03:30 PM", "event": "Standard close", "impact": "Daily settlement"},
            ],
        },
    }
