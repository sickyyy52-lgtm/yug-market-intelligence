"""Historian — Yug's memory layer.

Captures end-of-day snapshots so "yesterday" is real, not stub text.
Captures weekly summaries so the weekend Brief has substance.

Public API:
  Historian              — the service (write/read DayRecord & WeekRecord)
  compose_daily_brief    — turn yesterday's DayRecords into the morning brief
  compose_weekend_brief  — turn a WeekRecord into the weekend recap
  fetch_overnight_cues   — pull free overnight feeds (S&P, Crude, USD/INR)
"""
from .composer import compose_daily_brief, compose_weekend_brief
from .historian import Historian, configure, get_historian
from .models import DayRecord, MarketDaySummary, MarketWeekSummary, WeekRecord
from .news_rss import fetch_all_headlines, read_headlines, store_headlines
from .overnight import fetch_overnight_cues

__all__ = [
    "Historian", "configure", "get_historian",
    "DayRecord", "WeekRecord", "MarketDaySummary", "MarketWeekSummary",
    "compose_daily_brief", "compose_weekend_brief",
    "fetch_overnight_cues",
    "fetch_all_headlines", "read_headlines", "store_headlines",
]
