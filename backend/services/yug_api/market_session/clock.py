"""MarketClock — single source of truth for Indian equity-derivatives session state.

Yug consults this BEFORE writing or reading any signal.  Nothing else in the
system is permitted to guess at session state independently.

Session state machine (IST, weekday unless marked):

  08:00 – 09:08  PRE_OPEN              (auction window)
  09:08 – 09:15  PRE_OPEN              (auction concludes; quiet)
  09:15 – 09:30  CALIBRATING           (signals warm up — no direction yet)
  09:30 – 15:00  LIVE                  (full Yug operation)
  15:00 – 15:30  CLOSING_HOUR          (stable signal locks, no transitions)
  15:30 – 16:30  POST_CLOSE            (Historian writes EoD; signal frozen)
  16:30 – 23:00  EVENING_DIGEST        (recap + tomorrow brief composition)
  23:00 – 08:00  OFF_HOURS             (nothing live)

  Saturday/Sunday:        WEEKEND
  NSE/BSE holiday:        HOLIDAY

Override states (CP5+; stubs returned here for future readiness):
  EVENT_BLACKOUT          (RBI policy, Fed FOMC, budget)
  FEED_UNAVAILABLE        (Dhan silent >60s during LIVE)
  HALTED                  (exchange-wide trading halt)

Dev/test overrides (env vars):
  DEV_FORCE_MARKET_OPEN=true   → always returns LIVE (used by launcher + tests)
  MARKET_CLOCK_NOW=<iso ts>    → freezes "now" to a specific moment (tests only)
"""
from __future__ import annotations

import json
import logging
import os
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from enum import Enum
from pathlib import Path
from zoneinfo import ZoneInfo

log = logging.getLogger(__name__)

IST = ZoneInfo("Asia/Kolkata")


# ─────────────────────────────────────────────────────────────────────────────
# Session states
# ─────────────────────────────────────────────────────────────────────────────

class SessionState(str, Enum):
    PRE_OPEN          = "PRE_OPEN"
    CALIBRATING       = "CALIBRATING"
    LIVE              = "LIVE"
    CLOSING_HOUR      = "CLOSING_HOUR"
    POST_CLOSE        = "POST_CLOSE"
    EVENING_DIGEST    = "EVENING_DIGEST"
    OFF_HOURS         = "OFF_HOURS"
    WEEKEND           = "WEEKEND"
    HOLIDAY           = "HOLIDAY"
    EVENT_BLACKOUT    = "EVENT_BLACKOUT"   # reserved for CP5
    FEED_UNAVAILABLE  = "FEED_UNAVAILABLE" # reserved for CP5
    HALTED            = "HALTED"           # reserved for CP5


# States in which the signal store accepts writes.
# CALIBRATING is included because the stabilizer needs raw samples to warm up,
# even though it won't emit a directional state yet.
WRITABLE_STATES: frozenset[SessionState] = frozenset({
    SessionState.CALIBRATING,
    SessionState.LIVE,
    SessionState.CLOSING_HOUR,   # final hour: strength can update, transitions locked
})

# States in which Yug shows "live" UI (vs frozen/closed mode).
LIVE_FACING_STATES: frozenset[SessionState] = frozenset({
    SessionState.CALIBRATING,
    SessionState.LIVE,
    SessionState.CLOSING_HOUR,
})

# Human-readable labels
STATE_LABELS: dict[SessionState, str] = {
    SessionState.PRE_OPEN:         "Pre-open auction",
    SessionState.CALIBRATING:      "Calibrating",
    SessionState.LIVE:             "Live",
    SessionState.CLOSING_HOUR:     "Final hour",
    SessionState.POST_CLOSE:       "Markets closed for today",
    SessionState.EVENING_DIGEST:   "Evening digest",
    SessionState.OFF_HOURS:        "Markets closed",
    SessionState.WEEKEND:          "Markets closed for the weekend",
    SessionState.HOLIDAY:          "Exchange holiday",
    SessionState.EVENT_BLACKOUT:   "Paused for scheduled event",
    SessionState.FEED_UNAVAILABLE: "Live feed unavailable",
    SessionState.HALTED:           "Trading halted",
}


# ─────────────────────────────────────────────────────────────────────────────
# Session info dataclass — the full state for an API response
# ─────────────────────────────────────────────────────────────────────────────

@dataclass
class SessionInfo:
    now_ist:          datetime
    state:            SessionState
    state_label:      str
    is_live_facing:   bool
    allows_writes:    bool
    is_trading_day:   bool
    trading_day_iso:  str | None        # the date Yug attributes signals to
    next_open_ist:    datetime | None
    next_open_label:  str | None
    next_event_label: str
    last_close_ist:   datetime | None
    holiday_name:     str | None        # populated when state=HOLIDAY
    blackout:         dict | None = None     # CP5: active event blackout info
    upcoming_event:   dict | None = None     # CP5: event coming in <60 min

    def to_dict(self) -> dict:
        return {
            "now_ist": self.now_ist.isoformat(),
            "state": self.state.value,
            "state_label": self.state_label,
            "is_live_facing": self.is_live_facing,
            "allows_writes": self.allows_writes,
            "is_trading_day": self.is_trading_day,
            "trading_day": self.trading_day_iso,
            "next_open_ist": self.next_open_ist.isoformat() if self.next_open_ist else None,
            "next_open_label": self.next_open_label,
            "next_event_label": self.next_event_label,
            "last_close_ist": self.last_close_ist.isoformat() if self.last_close_ist else None,
            "holiday_name": self.holiday_name,
            "blackout": self.blackout,
            "upcoming_event": self.upcoming_event,
        }


# ─────────────────────────────────────────────────────────────────────────────
# Trading calendar loader
# ─────────────────────────────────────────────────────────────────────────────

_CALENDAR_CACHE: dict[int, set[date]] = {}
_HOLIDAY_NAMES_CACHE: dict[date, str] = {}


def _calendar_dir() -> Path:
    return Path(__file__).parent


def _load_calendar(year: int) -> tuple[set[date], dict[date, str]]:
    """Load holiday dates + names for the given year from JSON. Returns ({dates}, {date: name})."""
    if year in _CALENDAR_CACHE:
        return _CALENDAR_CACHE[year], _HOLIDAY_NAMES_CACHE

    path = _calendar_dir() / f"calendar_{year}.json"
    if not path.exists():
        log.warning("MarketClock: no calendar for year %d at %s — treating no days as holidays", year, path)
        _CALENDAR_CACHE[year] = set()
        return set(), {}

    with path.open() as f:
        data = json.load(f)

    holidays_set: set[date] = set()
    name_map: dict[date, str] = {}
    for h in data.get("holidays", []):
        try:
            d = date.fromisoformat(h["date"])
            holidays_set.add(d)
            name_map[d] = h.get("name", "Exchange holiday")
        except (ValueError, KeyError) as e:
            log.error("MarketClock: bad holiday entry %s: %s", h, e)

    _CALENDAR_CACHE[year] = holidays_set
    _HOLIDAY_NAMES_CACHE.update(name_map)
    return holidays_set, name_map


# ─────────────────────────────────────────────────────────────────────────────
# MarketClock
# ─────────────────────────────────────────────────────────────────────────────

# Trading session boundaries (IST)
_PRE_OPEN_START   = time(8, 0)
_CALIBRATE_START  = time(9, 15)
_LIVE_START       = time(9, 30)
_CLOSING_START    = time(15, 0)
_POST_CLOSE_START = time(15, 30)
_EVENING_START    = time(16, 30)
_OFF_HOURS_START  = time(23, 0)


class MarketClock:
    """Stateless arbiter of session state.  Cheap to call; safe to call often."""

    # ── time helpers ────────────────────────────────────────────────────────
    @staticmethod
    def now_ist() -> datetime:
        """Current IST time. Honours MARKET_CLOCK_NOW env var for tests."""
        override = os.getenv("MARKET_CLOCK_NOW")
        if override:
            try:
                dt = datetime.fromisoformat(override)
                if dt.tzinfo is None:
                    dt = dt.replace(tzinfo=IST)
                return dt.astimezone(IST)
            except ValueError:
                log.warning("MARKET_CLOCK_NOW='%s' is not valid ISO datetime — ignoring", override)
        return datetime.now(IST)

    @staticmethod
    def _holiday_set(year: int) -> set[date]:
        return _load_calendar(year)[0]

    @staticmethod
    def _holiday_name(d: date) -> str | None:
        _load_calendar(d.year)  # populate cache
        return _HOLIDAY_NAMES_CACHE.get(d)

    @classmethod
    def _is_trading_day(cls, d: date) -> bool:
        if d.weekday() >= 5:
            return False
        return d not in cls._holiday_set(d.year)

    @classmethod
    def _next_trading_day(cls, after: date) -> date:
        d = after + timedelta(days=1)
        for _ in range(15):  # safety cap (longer than any plausible holiday cluster)
            if cls._is_trading_day(d):
                return d
            d += timedelta(days=1)
        return d  # fallback — shouldn't happen with valid calendar

    @classmethod
    def _prev_trading_day(cls, before: date) -> date:
        d = before - timedelta(days=1)
        for _ in range(15):
            if cls._is_trading_day(d):
                return d
            d -= timedelta(days=1)
        return d

    # ── core state resolution ──────────────────────────────────────────────
    @classmethod
    def current_state(cls) -> SessionState:
        # Dev/test override — always live
        if os.getenv("DEV_FORCE_MARKET_OPEN", "").lower() == "true":
            return SessionState.LIVE

        now = cls.now_ist()
        d = now.date()

        # Weekend
        if d.weekday() >= 5:
            return SessionState.WEEKEND

        # Holiday
        if d in cls._holiday_set(d.year):
            return SessionState.HOLIDAY

        # CP5: Event blackout overrides session state during the live window.
        # Imported lazily to avoid circular import (events/ → market_session/).
        try:
            from ..events import is_in_blackout
            if is_in_blackout(now):
                return SessionState.EVENT_BLACKOUT
        except Exception:
            pass

        # Weekday — split by time of day
        t = now.time()
        if t < _PRE_OPEN_START:
            return SessionState.OFF_HOURS
        if t < _CALIBRATE_START:
            return SessionState.PRE_OPEN
        if t < _LIVE_START:
            return SessionState.CALIBRATING
        if t < _CLOSING_START:
            return SessionState.LIVE
        if t < _POST_CLOSE_START:
            return SessionState.CLOSING_HOUR
        if t < _EVENING_START:
            return SessionState.POST_CLOSE
        if t < _OFF_HOURS_START:
            return SessionState.EVENING_DIGEST
        return SessionState.OFF_HOURS

    # ── convenience predicates ─────────────────────────────────────────────
    @classmethod
    def is_live_facing(cls) -> bool:
        return cls.current_state() in LIVE_FACING_STATES

    @classmethod
    def allows_signal_write(cls) -> bool:
        return cls.current_state() in WRITABLE_STATES

    # ── trading day attribution ────────────────────────────────────────────
    @classmethod
    def trading_day(cls) -> date | None:
        """The date Yug attributes the current signal to.

        - During a trading day's session (PRE_OPEN..POST_CLOSE) → today
        - During evening digest of a trading day → today
        - During off-hours / weekend / holiday → the most recent past trading day
          (so Friday remains attributed Friday all weekend, until Monday's PRE_OPEN)
        """
        state = cls.current_state()
        now = cls.now_ist()
        today = now.date()

        if state in (SessionState.PRE_OPEN, SessionState.CALIBRATING, SessionState.LIVE,
                     SessionState.CLOSING_HOUR, SessionState.POST_CLOSE,
                     SessionState.EVENING_DIGEST):
            return today
        if state == SessionState.OFF_HOURS:
            # Late night of a trading day → still today's session for archival
            return today if cls._is_trading_day(today) else cls._prev_trading_day(today)
        if state in (SessionState.WEEKEND, SessionState.HOLIDAY):
            return cls._prev_trading_day(today)
        return today

    # ── next-event computation ─────────────────────────────────────────────
    @classmethod
    def next_open_ist(cls) -> datetime:
        """Datetime of the next 9:15 IST market open (skipping weekends/holidays)."""
        now = cls.now_ist()
        today = now.date()

        # If today is a trading day and we haven't passed 9:15 yet → today
        if cls._is_trading_day(today) and now.time() < _CALIBRATE_START:
            return datetime.combine(today, _CALIBRATE_START, IST)

        # Otherwise → next trading day at 9:15
        nxt = cls._next_trading_day(today)
        return datetime.combine(nxt, _CALIBRATE_START, IST)

    @classmethod
    def last_close_ist(cls) -> datetime:
        """Datetime of the most recent 15:30 IST market close."""
        now = cls.now_ist()
        today = now.date()
        # If today is a trading day AND we've crossed 15:30 → today's close
        if cls._is_trading_day(today) and now.time() >= _POST_CLOSE_START:
            return datetime.combine(today, _POST_CLOSE_START, IST)
        # Otherwise — most recent prior trading day
        prev = cls._prev_trading_day(today)
        return datetime.combine(prev, _POST_CLOSE_START, IST)

    @classmethod
    def _next_event_label(cls) -> str:
        state = cls.current_state()
        if state in LIVE_FACING_STATES:
            return "Markets close at 3:30 PM"
        nxt = cls.next_open_ist()
        return f"Markets open {nxt.strftime('%a %H:%M IST')}"

    # ── full info dump ─────────────────────────────────────────────────────
    @classmethod
    def state_info(cls) -> SessionInfo:
        state = cls.current_state()
        now = cls.now_ist()
        trading_day = cls.trading_day()
        is_live_facing = state in LIVE_FACING_STATES
        nxt_open = None if is_live_facing else cls.next_open_ist()
        nxt_open_label = None
        if nxt_open is not None:
            # "Mon 09:15 IST" / "Tomorrow 09:15 IST" / "Today 09:15 IST"
            today = now.date()
            d = nxt_open.date()
            if d == today:
                nxt_open_label = f"Today at {nxt_open.strftime('%H:%M IST')}"
            elif d == today + timedelta(days=1):
                nxt_open_label = f"Tomorrow at {nxt_open.strftime('%H:%M IST')}"
            else:
                nxt_open_label = nxt_open.strftime("%A, %d %b · %H:%M IST")

        holiday_name = None
        if state == SessionState.HOLIDAY:
            holiday_name = cls._holiday_name(now.date())

        # CP5: enrich with event blackout details when active
        blackout_info = None
        upcoming_event = None
        try:
            from ..events import active_blackout, next_event_within
            ev = active_blackout(now)
            if ev:
                start, end = ev.blackout_window()
                blackout_info = {
                    "event_name": ev.name,
                    "category":   ev.category,
                    "event_ts":   ev.ts_ist.isoformat(),
                    "starts_at":  start.isoformat(),
                    "ends_at":    end.isoformat(),
                }
            elif is_live_facing:
                # show "RBI policy in 12 min" warning when within an hour
                nxt = next_event_within(now, minutes=60)
                if nxt:
                    upcoming_event = {
                        "event_name": nxt.name,
                        "category":   nxt.category,
                        "event_ts":   nxt.ts_ist.isoformat(),
                        "minutes_until": int((nxt.ts_ist - now).total_seconds() / 60),
                    }
        except Exception:
            pass

        return SessionInfo(
            now_ist=now,
            state=state,
            state_label=STATE_LABELS[state],
            is_live_facing=is_live_facing,
            allows_writes=state in WRITABLE_STATES,
            is_trading_day=cls._is_trading_day(now.date()),
            trading_day_iso=trading_day.isoformat() if trading_day else None,
            next_open_ist=nxt_open,
            next_open_label=nxt_open_label,
            next_event_label=cls._next_event_label(),
            last_close_ist=cls.last_close_ist(),
            holiday_name=holiday_name,
            blackout=blackout_info,
            upcoming_event=upcoming_event,
        )


# Module-level singleton accessor (kept as a function so tests can monkey-patch)
def get_clock() -> type[MarketClock]:
    return MarketClock
