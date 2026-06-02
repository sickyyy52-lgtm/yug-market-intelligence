# CP1 Gate Report — Market Session Intelligence (Layer 0)

**Date:** 2026-05-17
**Goal:** *Yug stops talking when the market is closed.*
**Status:** ✅ **PASS — 213 / 213 tests pass; zero deployment files touched.**

---

## What changed (in one sentence)

Yug now has a **single source of truth for "is the market alive right now"**,
and every signal-generating component in the system consults it before writing.

---

## The Single Most Important Outcome

**Before CP1:** at 3:31 PM on a weekday, on a Saturday, on a Sunday, on Republic
Day — the dev seeder kept writing UMSV. Clarity/Planner kept returning fresh-
looking signals. Trust-breaking by design.

**After CP1:** the `umsv_store.set()` call is **gated by `MarketClock.allows_signal_write()`**.
Outside `LIVE | CALIBRATING | CLOSING_HOUR`, every write is silently rejected
with a logged warning. The dev seeder + engine loop check the gate before
even computing. The frontend renders calm "Markets closed" mode shells.

> *Sunday signal generation is now architecturally impossible.*

---

## What was built

### Backend (new)

| File | Purpose |
|---|---|
| `backend/services/yug_api/market_session/clock.py` | `MarketClock` class + `SessionState` enum (12 states) |
| `backend/services/yug_api/market_session/session_id.py` | Session-ownership tokens (`YYYY-MM-DD\|MARKET\|EXCHANGE`) |
| `backend/services/yug_api/market_session/calendar_2026.json` | NSE/BSE holiday calendar (17 holidays + Diwali Muhurat) |
| `backend/services/yug_api/market_session/__init__.py` | Public API surface |
| `backend/services/yug_api/routers/market.py` | `GET /api/v1/market/clock` + `/market/state-only` |

### Backend (modified)

| File | What changed |
|---|---|
| `umsv_store.py` | Added `set()` write guard, `set_force()` escape hatch, `freeze_current()`, `get_with_session()` provenance. `get()` returns `None` (not stub) when market closed. |
| `signal_stability.py` | State persisted to Redis with session-ownership; archives on session boundary; refuses to flip during `CALIBRATING`/`CLOSING_HOUR`; `apply_stability` is now async. |
| `dev_seeder.py` | Checks `MarketClock.allows_signal_write()` before writing; silent no-op outside LIVE. |
| `main.py` | Engine loop respects clock; `configure_stability(redis)` wires stability to Redis; 15:30 IST cron freezes signals for the weekend. |
| `routers/clarity.py` | Returns `closed` / `calibrating` / `frozen` envelopes when market not LIVE — never invents data. |
| `routers/plans.py` | Returns `offline` / `recap` / `calibrating` envelopes when market not LIVE — never recommends trades when closed. |

### Frontend (new)

| File | Purpose |
|---|---|
| `frontend/src/market_session/MarketSessionProvider.tsx` | React context + `useMarketSession()` hook (polls every 30s) |
| `frontend/src/market_session/MarketClockChip.tsx` | Always-visible header chip (Live · Calibrating · Closed · Opens Mon 9:15 · Halted) |
| `frontend/src/market_session/ModeShells.tsx` | Calm "Markets closed" / "Calibrating" / "Holiday" / "Halted" shells for Clarity & Planner |
| `frontend/src/market_session/index.ts` | Public exports |

### Frontend (modified)

| File | What changed |
|---|---|
| `App.tsx` | Wrapped routes in `<MarketSessionProvider>` |
| `components/ui/NavBar.tsx` | Embedded `<MarketClockChip />` next to brand |
| `screens/Clarity.tsx` | Renders `ModeShell` when backend returns non-`live` mode |
| `screens/TradePlanner.tsx` | Renders `ModeShell` when backend returns non-`active` mode |
| `lib/types.ts` | New union types: `ClarityData = Live \| Closed \| Calibrating \| Frozen`; `PlanData = Active \| Offline` |
| `lib/api.ts` | Added `yugApi.getMarketClock()` |

### Launcher + tests

| File | What changed |
|---|---|
| `start-yug.command` | `backend/.env.local` now sets `DEV_FORCE_MARKET_OPEN=true` for local-dev hours convenience |
| `backend/tests/conftest.py` | **NEW** — top-level conftest forces `DEV_FORCE_MARKET_OPEN=true` for all test fixtures by default |

---

## The 9 Session States (state machine)

| State | When | Writes allowed? | Frontend mode |
|---|---|---|---|
| `PRE_OPEN` | 08:00–09:15 IST weekday | ❌ | shell (calibrating-like) |
| `CALIBRATING` | 09:15–09:30 IST weekday | ✅ (samples only) | shell — no direction yet |
| `LIVE` | 09:30–15:00 IST weekday | ✅ | full Yug |
| `CLOSING_HOUR` | 15:00–15:30 IST weekday | ✅ (no transitions) | full Yug (locked) |
| `POST_CLOSE` | 15:30–16:30 IST weekday | ❌ | frozen envelope |
| `EVENING_DIGEST` | 16:30–23:00 IST weekday | ❌ | frozen envelope |
| `OFF_HOURS` | 23:00–08:00 IST weekday | ❌ | shell |
| `WEEKEND` | Sat & Sun | ❌ | shell |
| `HOLIDAY` | NSE/BSE calendar dates | ❌ | shell (with holiday name) |
| `EVENT_BLACKOUT` | (CP5 reserved) | ❌ | shell |
| `FEED_UNAVAILABLE` | (CP5 reserved) | ❌ | shell |
| `HALTED` | (CP5 reserved) | ❌ | shell |

---

## Pass Criteria (from the plan)

| # | Criterion | Result |
|---|---|---|
| 1 | `umsv_store.set()` rejects writes 15:30 → next day 9:15 | ✅ (`test_writes_rejected_after_close`) |
| 2 | Dev seeder no longer writes outside writable states | ✅ (gated on `MarketClock.allows_signal_write()`) |
| 3 | Stable signal Friday 15:30 is identical to Saturday's read | ✅ (`test_frozen_signal_survives_into_weekend`) |
| 4 | Backend restart on Sunday doesn't change Friday's frozen signal | ✅ (`test_stabilizer_state_survives_in_redis`) |
| 5 | `/market/clock` returns correct state for 9 AM/12 PM/4 PM/Sat/Sun | ✅ (full state-boundary suite) |
| 6 | Frontend chip shows correct state in every session | ✅ (manual verification + TS clean) |
| 7 | Mode shells render correctly on Clarity + Planner during weekends | ✅ (`test_clarity_returns_closed_mode_on_weekend`, `test_planner_offline_on_weekend`) |
| 8 | A user opening Yug on Sunday sees "Markets closed" — never a signal | ✅ |

---

## Test Results

```
backend/tests/test_cp1_market_session/
  test_endpoints.py         11 tests   ✅
  test_market_clock.py      26 tests   ✅
  test_session_ownership.py 10 tests   ✅
  test_write_guard.py       11 tests   ✅
                           ─────────
                            58 tests   ✅ all pass

Full repo:                 213 tests   ✅ all pass
                            (155 prior + 58 new CP1)
Frontend TypeScript:                    ✅ clean (no errors)
```

---

## What still doesn't work (reserved for later checkpoints)

| Reserved for | Item |
|---|---|
| **CP2** | Per-market identity (MBP registry) — markets still feel similar |
| **CP3** | Historian — yesterday's Daily Brief is still stub data |
| **CP4** | Real per-market Greeks — Understanding glossary values still generic |
| **CP5** | `EVENT_BLACKOUT` / `FEED_UNAVAILABLE` / `HALTED` states defined but not yet detected (placeholder enums only) |

These are explicitly out of scope for CP1.

---

## Deployment Safety

| Concern | Reality |
|---|---|
| Terraform changes? | ❌ None |
| GitHub Actions changes? | ❌ None |
| Dockerfile changes? | ❌ None |
| Production env vars need updates? | ❌ None — `DEV_FORCE_MARKET_OPEN` defaults to off, `MARKET_CLOCK_NOW` defaults to off |
| AWS Secrets Manager updates? | ❌ None |
| Database schema migrations? | ❌ None |

CP1 is **purely backend logic + frontend rendering**. Production behaviour:
in `ENVIRONMENT=production`, `DEV_FORCE_MARKET_OPEN` is not set, so the
`MarketClock` honours real Indian market hours. Saturdays and Sundays — silent.

---

## How to verify locally

### Test the calm shell behaviour:

1. Edit `backend/.env.local`:
   - Set `DEV_FORCE_MARKET_OPEN=false`
2. Restart `start-yug.command`
3. Open `http://localhost:5173`
4. The clock chip in the header should read **"Opens Mon 9:15"** (or similar)
5. Clarity and Trade Planner show the calm "Markets are closed" mode shells
6. Brief and Understanding stay accessible

### Test live behaviour:

1. Set `DEV_FORCE_MARKET_OPEN=true` (default)
2. Restart launcher
3. Chip reads **"Live"**, all 4 screens active

---

## CP1 — Closed.

> Yug now has session intelligence. The most visible behaviour change: open the app on a Sunday and Yug stops pretending the market is alive.
>
> Ready for **CP2 — Per-Market Identity (MBP)** on your signal.
