# CP6.5 Gate Report — Dhan Token Rotation

**Date:** 2026-05-21
**Goal:** *Rotate the daily-expiring Dhan access token from a phone in 30 seconds — no redeploy, no downtime, no hardcoded fallbacks.*
**Status:** ✅ **PASS — 407 / 408 tests pass (1 pre-existing CP07 failure unrelated); zero deployment files touched; frontend renders clean with zero console errors.**

---

## What changed (one sentence)

A Redis-backed token store with 23 h TTL replaces the `DHAN_ACCESS_TOKEN` env var as the live feed's credential source; the founder rotates daily from a mobile-friendly `/admin/rotate` page that hot-swaps the token and triggers a 5-second WS reconnect — with CP5's `FEED_UNAVAILABLE` state as the graceful fallback if rotation is forgotten.

---

## The Single Most Important Outcome

**Before CP6.5:**
- Token lived in `DHAN_ACCESS_TOKEN` env var, baked into Render at deploy time
- Daily rotation required: edit Render env var → trigger redeploy → 30–60 s downtime → WS subscribers dropped → in-memory state lost
- If founder forgot, the next morning's market open would silently fail with a 401 on every WS reconnect attempt — no user-visible signal
- No audit of who rotated what, when

**After CP6.5:**
- Token lives in Redis (`dhan:access_token`) with a 23 h TTL — one hour shorter than Dhan's 24 h, so the system enters `FEED_UNAVAILABLE` proactively rather than sending stale credentials
- Founder opens bookmarked `/admin/rotate` page on phone → pastes new token → tap → done. ~30 seconds. No redeploy.
- WS reconnect takes ~5 s (only the WS handshake re-runs; engine pipeline state, Redis-cached signals, and APScheduler jobs all stay alive)
- Rotation audited: every status response shows `set_by` (admin email) and `set_at_ts`
- If rotation is forgotten: Redis TTL expires → next reconnect fails → `feed_health.mark_tick()` goes silent → CP5's `FEED_UNAVAILABLE` mode shell renders calmly
- 08:00 IST Web Push reminder fires when TTL < 8 h (uses CP9 push infra, costs zero)

---

## What was built

### New backend module

| File | Purpose |
|---|---|
| `services/yug_api/dhan_token_store.py` | Redis-backed token store with 23 h TTL, env-var bootstrap fallback, audit fields (`set_by`, `set_at_ts`), and a `get_status()` diagnostic that never returns the token value itself |

### Modified backend

| File | What changed |
|---|---|
| `services/yug_api/feed_consumer.py` | `_DhanWSAdapter._current_token()` reads from `dhan_token_store` on every connect; `_connect()` returns False (no crash) when no token is available; new `request_reconnect()` on both adapter and consumer for hot-swap |
| `services/yug_api/routers/admin.py` | Two new endpoints: `GET /admin/dhan/token/status` (TTL, set_by, set_at — no token value), `POST /admin/dhan/token` (rotate + trigger reconnect, audit-logged) |
| `services/yug_api/main.py` | Wire `configure_dhan_token_store(redis)` in lifespan; 08:00 IST APScheduler job sends rotation-reminder push when TTL < 8 h |
| `services/yug_api/push_sender.py` | New `dhan_token_reminder_payload(hours_remaining)` builder |

### New frontend

| File | Purpose |
|---|---|
| `frontend/src/screens/AdminRotateToken.tsx` | Mobile-friendly rotation page: status card (TTL countdown, source badge, last-rotated metadata), token textarea with min-length check, success/error feedback, 30 s auto-refresh of status |
| `frontend/src/lib/api.ts` | New `adminApi` with `getDhanTokenStatus()` + `rotateDhanToken(token)` typed helpers |
| `frontend/src/App.tsx` | New route `/admin/rotate` (auth-gated via existing `RequireAuth`) |

### Tests

| File | Tests |
|---|---|
| `tests/test_cp6_5_token_rotation/test_token_store.py` | 10 — get/set/TTL/status/env-fallback/whitespace/never-leak-token |
| `tests/test_cp6_5_token_rotation/test_rotation_endpoint.py` | 11 — auth gating, validation, consumer-reconnect integration, audit trail |
| `tests/test_cp6_5_token_rotation/test_consumer_integration.py` | 4 — `request_reconnect()` delegation, safety when adapter missing |
| `tests/test_cp6_5_token_rotation/test_adapter_token_source.py` | 3 — adapter reads from Redis store, env fallback, refuses to connect without token |

---

## Pass criteria

| # | Criterion | Result |
|---|---|---|
| 1 | Token stored in Redis with 23 h TTL | ✅ `test_set_token_persists_to_redis`, `test_status_after_set_shows_redis_source` |
| 2 | Env var serves as bootstrap fallback only when Redis is empty | ✅ `test_get_token_falls_back_to_env_var`, `test_set_token_persists_to_redis` (Redis wins when both present) |
| 3 | Status endpoint never returns the token value | ✅ `test_status_never_returns_token_value` |
| 4 | Both endpoints require `admin:write` scope | ✅ `test_status_endpoint_rejects_non_admin`, `test_rotate_rejects_non_admin`, plus 401 tests |
| 5 | Empty / too-short tokens rejected | ✅ `test_rotate_rejects_empty_token`, `test_rotate_rejects_too_short_token` |
| 6 | Rotation triggers feed consumer reconnect | ✅ `test_rotate_triggers_consumer_reconnect` (asserts `request_reconnect()` awaited) |
| 7 | Adapter reads fresh token on every connect | ✅ `test_current_token_returns_redis_value` |
| 8 | Adapter refuses to connect with no token (graceful) | ✅ `test_connect_returns_false_when_no_token` |
| 9 | Audit trail: rotation records admin email | ✅ `test_rotation_audit_records_admin_email` |
| 10 | Rotation continues if consumer reconnect fails | ✅ `test_rotate_continues_if_consumer_reconnect_fails` |
| 11 | Frontend page renders, typechecks, validates input | ✅ Browser preview verified: clean snapshot, zero console errors, button disabled on empty input |

---

## Test Results

```
backend/tests/test_cp6_5_token_rotation/
  test_token_store.py                10 tests   ✅
  test_rotation_endpoint.py          11 tests   ✅
  test_consumer_integration.py        4 tests   ✅
  test_adapter_token_source.py        3 tests   ✅
                                   ─────────
                                    28 tests   ✅

Full repo:                        408 collected
                                  407 passed   ✅
                                    1 failed   ⚠  (pre-existing: test_cp07/test_websocket.py — fakeredis event-loop issue)

Frontend typecheck:                          ✅ clean (tsc --noEmit)
Frontend page render (/admin/rotate):        ✅ no console errors, graceful error UI when backend absent
```

---

## What the user (founder) sees

### Morning rotation flow — 08:30 IST

1. Phone push notification: **"Rotate Dhan token — Token expires in ~6h. Open /admin/rotate."**
2. Tap → opens `yug.app/admin/rotate` (bookmarked)
3. Status card shows: **"Expires in 5h 47m · Set at: 2026-05-20 09:12 IST · Rotated by: akshay@arthaura.in"**
4. In a separate tab: open Dhan's token page → copy fresh JWT
5. Paste into the textarea → tap **"Rotate Now"**
6. Within 1 s: green confirmation **"✓ Token rotated · feed reconnecting"**
7. Status card refreshes: TTL resets to 22h 59m, source remains `redis`
8. Behind the scenes: `request_reconnect()` fires → adapter closes WS → next stream iteration reconnects with the new token → `feed_health.mark_tick()` resumes → MarketClock state returns to `LIVE` → CP5 transition banner announces the recovery on Clarity

### Forgot-to-rotate flow

1. Redis TTL expires at hour 23 (one hour before Dhan's hard expiry)
2. `_current_token()` returns `None` → `_connect()` logs a warning and returns False without attempting WS
3. `feed_health.mark_tick()` stops being called → after 60 s, `is_feed_healthy()` returns False
4. `MarketClock.current_state()` returns `FEED_UNAVAILABLE`
5. Frontend renders the existing CP5 calm "feed unavailable" mode shell — no stale prices, no lie, no crash
6. Founder rotates → next reconnect attempt succeeds → recovery banner

---

## Why this beats the alternatives (recap from the design discussion)

| Property | Env var + redeploy | This approach |
|---|---|---|
| Downtime per rotation | 30–60 s (full restart) | ~5 s (WS reconnect only) |
| WS subscribers preserved | ❌ | ✅ |
| Engine pipeline state preserved | ❌ | ✅ |
| APScheduler jobs preserved | ❌ | ✅ |
| Requires Render dashboard access | ✅ | ❌ (phone-only) |
| Auditable | ❌ | ✅ (`set_by`, `set_at_ts`) |
| Token never logged | ⚠ depends | ✅ (status endpoint never returns it; logs only `set_by`) |
| Recovery if forgotten | Total outage | Graceful `FEED_UNAVAILABLE` shell |

---

## Deployment Safety

| Concern | Reality |
|---|---|
| Terraform changes? | ❌ None |
| GitHub Actions changes? | ❌ None |
| Dockerfile changes? | ❌ None |
| Production env vars need updates? | ❌ None — `DHAN_ACCESS_TOKEN` keeps its role as the *first-deploy* bootstrap, then Redis takes over on first rotation |
| AWS Secrets Manager updates? | ❌ None |
| Database schema migrations? | ❌ None (Redis-only) |
| Existing token in env var continues to work until first rotation? | ✅ Yes — `_current_token()` falls back to env when Redis is empty |

---

## Reserved for later

| Item | Why deferred |
|---|---|
| Auto-rotation via Dhan's official refresh flow | Dhan provides no programmatic refresh — manual is the only option until they ship one |
| TOTP-based scripted login | Fragile (Dhan login DOM changes); founder rotation is already <30 s |
| Restrict `/admin/rotate` to a specific allowlist of emails | Out of scope — existing `admin:write` scope check is sufficient for V1 |
| Telegram-based rotation prompt | Explicitly off the table (locked decision: no Telegram bot) |
| WebAuthn / hardware key on rotation endpoint | Future hardening; admin JWT is sufficient for beta |

---

## CP6.5 — Closed.

> Daily Dhan token rotation now takes 30 seconds from a phone, with 5-second
> reconnect (not 60-second redeploy), full audit trail, graceful degradation,
> and an 08:00 IST push reminder if the founder is asleep. The env var is
> the bootstrap, Redis is the source of truth, and CP5's `FEED_UNAVAILABLE`
> mode is the safety net.
>
> Ready to ship to Render. Next: **CP7 — Option chain subscription** so the
> live feed actually drives the Igrix engines (currently only `_spot` is
> populated; `_legs` stays empty, engine loop skips every market).
