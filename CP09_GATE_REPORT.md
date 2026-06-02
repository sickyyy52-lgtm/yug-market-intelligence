# CP09 Gate Report — Push Notifications & Service Worker

**Date:** 2026-05-10  
**Status:** ✅ PASS — 35/35 tests

---

## Scope

CP09 wires Web Push (VAPID) notifications and upgrades the PWA service worker to handle push events. Exactly two notification types are ever sent, per the product spec.

---

## Changes Delivered

### Backend

#### `backend/services/yug_api/push_store.py` (new)
- Redis-backed push subscription store keyed by `push_subs:{user_id}`
- De-duplication by endpoint (re-registering same browser updates in-place, no duplicates)
- Cap of 20 subscriptions per user (oldest evicted)
- 90-day TTL, refreshed on re-subscribe
- `get_all_subscriptions()` for broadcast to all users

#### `backend/services/yug_api/push_sender.py` (new)
- VAPID key loading: env var → file path → ephemeral (dev fallback, same pattern as `jwt.py`)
- `PUBLIC_KEY_B64` — URL-safe base64 P-256 public key, exposed to frontend
- `send_push(subscription, payload)` — async wrapper around `pywebpush.webpush()`; returns bool; gracefully handles 410 Gone (expired subscriptions)
- `broadcast_push(subs, payload)` — concurrent send to N subscriptions via `asyncio.gather`
- `signal_change_payload(market_id, old_state, new_state)` — notification for state changes
- `daily_brief_payload()` — notification for morning brief

#### `backend/services/yug_api/routers/push.py` (new)
| Endpoint | Auth | Purpose |
|---|---|---|
| `GET /api/v1/push/vapid-public-key` | None | Return VAPID application server key |
| `POST /api/v1/push/subscribe` | JWT | Store browser push subscription |
| `DELETE /api/v1/push/subscribe` | JWT | Remove push subscription |
| `POST /api/v1/push/test` | JWT | Send test notification (dev) |

#### `backend/services/yug_api/main.py` (updated)
- `push_store = PushStore(redis)` added to `app.state`
- `_engine_loop` detects signal state changes via `_last_signal_state` in-process cache and calls `_push_signal_change()` on change
- `_push_daily_brief()` — async job function called by APScheduler
- APScheduler `AsyncIOScheduler` — CronTrigger at 03:00 UTC (= 08:30 IST) — started/stopped in lifespan

### Frontend

#### `frontend/src/sw.ts` (new — custom service worker)
- Switched vite-plugin-pwa from `generateSW` → `injectManifest` strategy
- Workbox precache + cleanupOutdatedCaches
- NetworkFirst for `/api/*` routes (fresh market data always preferred over cache)
- StaleWhileRevalidate for images
- `push` event handler: parses JSON payload, calls `showNotification` with icon/badge/tag
- `notificationclick` handler: focuses existing window or opens new one at `payload.url`

#### `frontend/src/lib/push.ts` (new)
- `requestPushPermission()` — wraps `Notification.requestPermission()`
- `subscribeToPush()` — fetches VAPID key, subscribes via `PushManager`, POSTs to backend
- `unsubscribeFromPush()` — `PushManager.getSubscription()` + unsubscribe + DELETE to backend
- `hasPushSubscription()` — checks active subscription status
- `urlBase64ToUint8Array()` — converts VAPID public key for `applicationServerKey`

#### `frontend/vite.config.ts` (updated)
- `strategies: 'injectManifest'`, `srcDir: 'src'`, `filename: 'sw.ts'`
- Added maskable icon entry to PWA manifest

#### `frontend/src/screens/Onboarding.tsx` (updated)
- New **step 4** (notification consent) after the name step
- Shows exactly 2 notification types: Daily Brief 8:30 AM + Read Change
- "Allow notifications" → `requestPushPermission()` + `subscribeToPush()` → `/login`
- "Maybe later" → `/login` (skips without blocking)

---

## Test Results

```
35 passed in 0.67s
```

| Test File | Tests | Coverage |
|---|---|---|
| `test_push_store.py` | 9 | add/retrieve, multi-device, dedup, remove, count, cross-user scan |
| `test_push_router.py` | 7 | VAPID key, subscribe (201/idempotent), unsubscribe (200/404), test push |
| `test_push_sender.py` | 11 | VAPID key format, payload shapes, send success/410/network-error, broadcast counts/partial |
| `test_signal_change_push.py` | 5 | state change → push, no-push when empty, daily brief, URL correctness, duplicate prevention |
| `test_daily_brief_scheduler.py` | 5 | cron at 03:00 UTC, daily cadence, IST equivalence, manual fire, no-op when empty |

---

## Architecture Decisions

| Decision | Rationale |
|---|---|
| Signal state cached in-process (`_last_signal_state`) | Avoids Redis round-trip on every 2s engine cycle |
| `broadcast_push` uses `asyncio.gather` | Concurrent sends — N subscriptions don't serialize |
| 410 Gone handled silently | Expired subscriptions are common; silent is correct; callers should prune |
| Scheduler at 03:00 UTC, not 08:30 IST cron string | APScheduler `CronTrigger` with `timezone="UTC"` is simpler to reason about |
| `injectManifest` over `generateSW` | Only `injectManifest` allows custom push/click event handlers in the SW |
| Push consent on Onboarding step 4 (not in-app later) | One-time moment; early consent with clear value prop |

---

## CP09 Gate Criteria

| Criterion | Status |
|---|---|
| VAPID key generated (ephemeral or env) | ✅ |
| Push subscription CRUD (store/retrieve/remove) | ✅ |
| REST endpoints: subscribe / unsubscribe / vapid-key | ✅ |
| Signal state change triggers push to all subscribers | ✅ |
| No duplicate push on same→same state | ✅ |
| Daily Brief scheduled at 08:30 IST (03:00 UTC) | ✅ |
| Service worker handles `push` event (show notification) | ✅ |
| Service worker handles `notificationclick` (open app at correct URL) | ✅ |
| Onboarding step 4: notification consent UX | ✅ |
| Frontend typecheck clean (`tsc --noEmit`) | ✅ |
| 35/35 tests pass | ✅ |

**CP09: PASS** ✅
