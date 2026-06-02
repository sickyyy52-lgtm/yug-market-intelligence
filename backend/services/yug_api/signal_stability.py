"""Signal Stability Layer — calm-first interpretation of raw engine output.

V2 changes (CP1):
  • State persisted to Redis (keyed by market_id), not process memory
  • Each stored state carries a `session_id` for ownership
  • When the current session_id differs from stored, we ARCHIVE the old state
    and reset for the new session — no carrying Friday's signal into Monday
  • Falls back gracefully to in-memory state if Redis is unreachable
  • EVENT_BLACKOUT / FEED_UNAVAILABLE refuse to flip state regardless of inputs
"""
from __future__ import annotations

import json
import logging
import os
import time
from dataclasses import asdict, dataclass, field
from typing import Any

from .market_session import MarketClock, SessionState, build_session_id, is_same_session

log = logging.getLogger(__name__)

# ── Tunables (env-overridable) ──────────────────────────────────────────────
_CONFIRM_SECONDS_DEFAULT = int(os.getenv("STABILITY_CONFIRM_SECONDS", "600"))
_LOCK_SECONDS_DEFAULT    = int(os.getenv("STABILITY_LOCK_SECONDS", "900"))
_HYSTERESIS_BUCKET_DELTA = int(os.getenv("STABILITY_HYSTERESIS", "1"))
_MIN_CONFIDENCE_FLOOR    = float(os.getenv("STABILITY_MIN_CONFIDENCE", "0.45"))
_MAX_INSTABILITY_CEIL    = float(os.getenv("STABILITY_MAX_INSTABILITY", "0.65"))

VALID_DISPLAYED_STATES = {"BULLISH", "BEARISH", "NEUTRAL", "STAND_ASIDE"}

# Redis key:  stable_signal:{market_id}
# TTL: 4 days — covers long-weekend frozen periods
_STABLE_KEY_TTL = 4 * 24 * 3600


# ─────────────────────────────────────────────────────────────────────────────
# Per-market state record (serialized to Redis)
# ─────────────────────────────────────────────────────────────────────────────

@dataclass
class _MarketState:
    market_id: str
    session_id: str
    displayed_state: str = "NEUTRAL"
    displayed_since_ts: float = field(default_factory=time.time)
    displayed_bucket: int = 2

    candidate_state: str | None = None
    candidate_since_ts: float = 0.0
    candidate_bucket: int = 0

    last_raw_state: str = "NEUTRAL"
    last_raw_bucket: int = 0

    transition_history: list[dict[str, Any]] = field(default_factory=list)

    def to_json(self) -> str:
        return json.dumps(asdict(self))

    @classmethod
    def from_json(cls, raw: str) -> "_MarketState":
        d = json.loads(raw)
        return cls(**d)


# ─────────────────────────────────────────────────────────────────────────────
# Per-process fallback cache (used when Redis is down OR for tests)
# ─────────────────────────────────────────────────────────────────────────────
_FALLBACK_STATES: dict[str, _MarketState] = {}


# ─────────────────────────────────────────────────────────────────────────────
# Module-level Redis handle — set by main.py at startup
# ─────────────────────────────────────────────────────────────────────────────
_REDIS = None  # type: ignore[var-annotated]


def configure(redis_client) -> None:
    """Wire the stabilizer to a Redis client.  Called once at app startup."""
    global _REDIS
    _REDIS = redis_client


# ─────────────────────────────────────────────────────────────────────────────
# Persistence helpers
# ─────────────────────────────────────────────────────────────────────────────

def _redis_key(market_id: str) -> str:
    return f"stable_signal:{market_id}"


async def _load_state(market_id: str) -> _MarketState | None:
    if _REDIS is None:
        return _FALLBACK_STATES.get(market_id)
    try:
        raw = await _REDIS.get(_redis_key(market_id))
        if raw:
            return _MarketState.from_json(raw)
    except Exception:
        log.debug("stability: redis load failed for %s — using fallback", market_id, exc_info=True)
        return _FALLBACK_STATES.get(market_id)
    return None


async def _save_state(state: _MarketState) -> None:
    _FALLBACK_STATES[state.market_id] = state
    if _REDIS is None:
        return
    try:
        await _REDIS.setex(_redis_key(state.market_id), _STABLE_KEY_TTL, state.to_json())
    except Exception:
        log.warning("stability: redis save failed for %s", state.market_id, exc_info=True)


async def _archive_state(state: _MarketState) -> None:
    """Move expired-session state to archive key.  Append-only history."""
    if _REDIS is None:
        return
    try:
        # Parse trading_day out of the session_id
        archive_key = f"signal_archive:{state.market_id}:{state.session_id.split('|')[0]}"
        # Use SETNX-like semantics: only write if not already there
        existing = await _REDIS.exists(archive_key)
        if not existing:
            await _REDIS.set(archive_key, state.to_json())
            log.info("stability: archived %s → %s (state=%s, since=%s)",
                     state.market_id, archive_key,
                     state.displayed_state, state.displayed_since_ts)
    except Exception:
        log.warning("stability: archive failed for %s", state.market_id, exc_info=True)


# ─────────────────────────────────────────────────────────────────────────────
# Helpers
# ─────────────────────────────────────────────────────────────────────────────

# Map SignalStrengthBucket enum names → 1-5 dot count.  Kept here (not in the
# shared schema) because the stabilizer is the only consumer of the integer form.
_BUCKET_NAME_TO_DOTS = {
    "VERY_STRONG": 5,
    "STRONG":      4,
    "MODERATE":    3,
    "WEAK":        2,
    "UNCLEAR":     1,
}


def _coerce_strength_bucket(raw) -> int:
    """Accept str ("VERY_STRONG"), int (4), or None → always return 1-5."""
    if raw is None:
        return 2
    if isinstance(raw, int):
        return max(1, min(5, raw))
    if isinstance(raw, str):
        if raw in _BUCKET_NAME_TO_DOTS:
            return _BUCKET_NAME_TO_DOTS[raw]
        # Numeric string like "4"
        try:
            return max(1, min(5, int(raw)))
        except ValueError:
            return 2
    try:
        return max(1, min(5, int(raw)))
    except (TypeError, ValueError):
        return 2


# ─────────────────────────────────────────────────────────────────────────────
# Stabilizer (async)
# ─────────────────────────────────────────────────────────────────────────────

class SignalStabilizer:
    """Per-market stabilizer.  State is loaded/saved to Redis each call."""

    def __init__(self, market_id: str):
        self.market_id = market_id

    # --- internal sub-state classification --------------------------------
    @staticmethod
    def _classify_raw(umsv: dict[str, Any]) -> tuple[str, int]:
        raw_state = umsv.get("signal_state", "NEUTRAL")
        # signal_strength_bucket can arrive as either a numeric dot count (1-5)
        # OR as the enum NAME string ("VERY_STRONG"/"STRONG"/"MODERATE"/...).
        # The engine pipeline writes the enum name; the dev seeder writes the
        # number.  Normalise both shapes to the 1-5 integer the stabilizer needs.
        raw_bucket = umsv.get("signal_strength_bucket",
                              umsv.get("strength_dots", 2))
        bucket = _coerce_strength_bucket(raw_bucket)
        confidence = float(umsv.get("bias_confidence", 0.6))
        instability = float(umsv.get("instability_score", 0.2))

        if confidence < _MIN_CONFIDENCE_FLOOR:
            return "STAND_ASIDE", 1
        if instability > _MAX_INSTABILITY_CEIL:
            return "STAND_ASIDE", 1

        sub_label_map = {
            "WEAK_BULLISH": "NEUTRAL",
            "WEAK_BEARISH": "NEUTRAL",
            "TRANSITIONAL_NEUTRAL": "NEUTRAL",
            "STRUCTURAL_UNCERTAINTY": "STAND_ASIDE",
        }
        if raw_state in sub_label_map:
            return sub_label_map[raw_state], bucket
        if raw_state in VALID_DISPLAYED_STATES:
            return raw_state, bucket
        return "NEUTRAL", bucket

    # --- main entry point ------------------------------------------------
    async def update(
        self,
        raw_umsv: dict[str, Any],
        *,
        confirm_seconds: int = _CONFIRM_SECONDS_DEFAULT,
        lock_seconds: int = _LOCK_SECONDS_DEFAULT,
    ) -> dict[str, Any]:
        now = time.time()
        current_session_id = build_session_id(self.market_id)

        # Load existing state (may be from previous session → archive + reset)
        state = await _load_state(self.market_id)
        if state is not None and not is_same_session(state.session_id, self.market_id):
            log.info("stability(%s): session boundary — archiving %s, starting fresh",
                     self.market_id, state.session_id)
            await _archive_state(state)
            state = None

        if state is None:
            state = _MarketState(
                market_id=self.market_id,
                session_id=current_session_id,
                displayed_state="NEUTRAL",
                displayed_since_ts=now,
                displayed_bucket=2,
            )

        # ── During CALIBRATING, never emit a directional state ──────────
        if MarketClock.current_state() == SessionState.CALIBRATING:
            await _save_state(state)  # persist any candidate-tracking work
            return self._emit(raw_umsv, state, now,
                              time_in_state=now - state.displayed_since_ts,
                              is_locked=False, force_state="CALIBRATING")

        # ── During CLOSING_HOUR, freeze transitions ─────────────────────
        if MarketClock.current_state() == SessionState.CLOSING_HOUR:
            await _save_state(state)
            return self._emit(raw_umsv, state, now,
                              time_in_state=now - state.displayed_since_ts,
                              is_locked=True)

        candidate, candidate_bucket = self._classify_raw(raw_umsv)
        state.last_raw_state = candidate
        state.last_raw_bucket = candidate_bucket

        time_in_state = now - state.displayed_since_ts
        in_lock = time_in_state < lock_seconds

        # ── 1. Hard lock after transition (Stand Aside escapes) ─────────
        if in_lock and candidate != state.displayed_state:
            if candidate != "STAND_ASIDE":
                await _save_state(state)
                return self._emit(raw_umsv, state, now, time_in_state, is_locked=True)

        # ── 2. Same state → reset candidate tracker, smooth bucket ──────
        if candidate == state.displayed_state:
            state.candidate_state = None
            state.candidate_since_ts = 0.0
            state.displayed_bucket = self._smooth_bucket(state.displayed_bucket,
                                                          candidate_bucket)
            await _save_state(state)
            return self._emit(raw_umsv, state, now, time_in_state, is_locked=False)

        # ── 3. New candidate ────────────────────────────────────────────
        # 3a. Hysteresis check
        if (candidate != "STAND_ASIDE" and
                candidate_bucket < state.displayed_bucket + _HYSTERESIS_BUCKET_DELTA):
            state.candidate_state = None
            await _save_state(state)
            return self._emit(raw_umsv, state, now, time_in_state, is_locked=False)

        # 3b. Persistence check
        if state.candidate_state != candidate:
            state.candidate_state = candidate
            state.candidate_since_ts = now
            state.candidate_bucket = candidate_bucket
            await _save_state(state)
            return self._emit(raw_umsv, state, now, time_in_state, is_locked=False)

        candidate_age = now - state.candidate_since_ts
        if candidate_age < confirm_seconds:
            await _save_state(state)
            return self._emit(raw_umsv, state, now, time_in_state, is_locked=False)

        # 3c. Promote candidate
        log.info("stability(%s): %s → %s after %.0fs (bucket %d→%d)",
                 self.market_id, state.displayed_state, candidate,
                 candidate_age, state.displayed_bucket, candidate_bucket)
        prev_state = state.displayed_state
        prev_bucket = state.displayed_bucket
        held_seconds = int(now - state.displayed_since_ts)

        state.transition_history.append({
            "from": prev_state,
            "to": candidate,
            "ts": now,
            "persisted_sec": round(candidate_age, 1),
        })
        state.displayed_state = candidate
        state.displayed_since_ts = now
        state.displayed_bucket = candidate_bucket
        state.candidate_state = None

        # ── CP5: emit audit entry for this transition ────────────────────
        try:
            from .audit import record_transition
            await record_transition(
                market_id=self.market_id,
                from_state=prev_state,
                to_state=candidate,
                held_seconds=held_seconds,
                raw_state=state.last_raw_state,
                candidate_age_s=int(candidate_age),
                bias_confidence=float(raw_umsv.get("bias_confidence", 0.6)),
                instability=float(raw_umsv.get("instability_score", 0.2)),
                session_id=state.session_id,
                reason=(
                    f"candidate persisted {int(candidate_age)}s; "
                    f"bucket {prev_bucket}→{candidate_bucket}"
                ),
            )
        except Exception:
            log.debug("stability: audit record failed (non-fatal)", exc_info=True)
        state.candidate_since_ts = 0.0

        await _save_state(state)
        return self._emit(raw_umsv, state, now, time_in_state=0.0, is_locked=False)

    # --- helpers ----------------------------------------------------------
    @staticmethod
    def _smooth_bucket(current: int, candidate: int) -> int:
        if candidate > current:
            return min(current + 1, candidate, 5)
        if candidate < current:
            return max(current - 1, candidate, 1)
        return current

    def _emit(self, raw_umsv: dict, state: _MarketState, now: float,
              time_in_state: float, is_locked: bool,
              force_state: str | None = None) -> dict[str, Any]:
        out = dict(raw_umsv)
        displayed = force_state or state.displayed_state
        out["signal_state"] = displayed
        out["signal_strength_bucket"] = state.displayed_bucket
        out["strength_dots"] = state.displayed_bucket
        out["session_id"] = state.session_id

        # CP5: surface confidence + instability in the emitted UMSV so the
        # frontend can render a "Bullish · 78% confidence" badge.
        raw_conf = float(raw_umsv.get("bias_confidence", 0.6))
        out["confidence"] = round(raw_conf, 2)
        out["confidence_label"] = _confidence_label(raw_conf)
        out["instability"] = round(float(raw_umsv.get("instability_score", 0.2)), 2)

        out["stability"] = {
            "stable_for_seconds": int(time_in_state),
            "stable_for_label": _format_duration(int(time_in_state)),
            "is_locked": is_locked,
            "raw_state": state.last_raw_state,
            "candidate_state": state.candidate_state,
            "candidate_age_sec":
                int(now - state.candidate_since_ts) if state.candidate_state else 0,
        }
        out["timestamp_ms"] = int(now * 1000)
        return out


# ─────────────────────────────────────────────────────────────────────────────
# Module-level conveniences
# ─────────────────────────────────────────────────────────────────────────────

_STABILIZERS: dict[str, SignalStabilizer] = {}


def get_stabilizer(market_id: str) -> SignalStabilizer:
    if market_id not in _STABILIZERS:
        _STABILIZERS[market_id] = SignalStabilizer(market_id)
    return _STABILIZERS[market_id]


async def apply_stability(market_id: str, raw_umsv: dict[str, Any]) -> dict[str, Any]:
    """Async wrapper used by the engine loop and dev seeder."""
    return await get_stabilizer(market_id).update(raw_umsv)


def _format_duration(seconds: int) -> str:
    if seconds < 60:
        return "just now"
    if seconds < 3600:
        m = seconds // 60
        return f"{m} minute{'s' if m != 1 else ''}"
    h = seconds // 3600
    m = (seconds % 3600) // 60
    if h < 4:
        return f"{h}h {m}m"
    return f"{h} hours"


def _confidence_label(conf: float) -> str:
    """Human label for a 0-1 confidence value."""
    if conf >= 0.80: return "High"
    if conf >= 0.65: return "Solid"
    if conf >= 0.50: return "Moderate"
    if conf >= 0.35: return "Soft"
    return "Low"
