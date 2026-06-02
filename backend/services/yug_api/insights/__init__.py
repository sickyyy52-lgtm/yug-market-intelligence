"""Daily-locked market insights — generated once, served to all users.

The anti-fluctuation rule:  the insight a user sees at 10:00 is the SAME
insight they see at 14:30.  Generated 15:45 IST after market close, locked
for the next trading day.

Public:
  generate_for_today(redis, umsv_store) → dict   # called by scheduler
  read_insights(redis, market, day_iso?)  → dict | None
  read_all_today(redis)                   → dict[market, dict]
"""
from .cache import read_insights, read_all_today, store_insights, today_key_part
from .generator import generate_for_today

__all__ = [
    "generate_for_today",
    "read_insights", "read_all_today", "store_insights", "today_key_part",
]
