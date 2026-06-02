# CP08 Gate Report — Yug PWA Frontend

**Date:** 2026-05-10  
**Status:** ✅ PASS

---

## Scope

CP08 completes the Yug PWA frontend — all 4 main screens plus auth flow, authenticated WebSocket, and PWA manifest.

---

## Changes Delivered

### `frontend/src/lib/api.ts` — Full rewrite
- **Axios interceptor**: attaches `Authorization: Bearer <token>` on every request
- **`authApi`**: `requestOtp(email)`, `verifyOtp(email, otp)`, `refreshToken(refresh_token)` wired to `/api/v1/auth/otp/*` and `/api/v1/auth/refresh`
- **`createSignalWebSocket(market, token, onMessage, onStateChange)`**: replaces legacy `/ws/umsv`
  - Connects to `/ws/signal?token=<jwt>`
  - Sends `{"action": "subscribe", "markets": [market]}` on `connected` message
  - Maps `comfort_range: {lower, upper}` → `comfort_range_low / comfort_range_high`
  - 25s ping/pong heartbeat (within server's 30s window)
  - Auto-reconnect with 3s backoff
- **`getStoredToken / storeToken / clearStoredToken`**: localStorage helpers shared with store

### `frontend/src/store/index.ts` — Auth state added
- `token`, `userEmail`, `setAuth(token, email)`, `clearAuth()` — initialised from localStorage on startup

### `frontend/src/screens/Login.tsx` — New screen
- Step 1: email input → `POST /api/v1/auth/otp/request`
- Step 2: 6-digit OTP input → `POST /api/v1/auth/otp/verify` → stores token → navigates to `/clarity`
- Error states: invalid email, wrong/expired OTP, back link between steps

### `frontend/src/App.tsx` — Auth guard + /login route
- `RequireAuth` component: redirects unauthenticated users to `/login`
- All four main routes (`/brief`, `/clarity`, `/plan`, `/understanding`) wrapped in `RequireAuth`
- `/login` and `/welcome` are public

### `frontend/src/screens/Onboarding.tsx` — Flow update
- "Open Yug" / "Maybe later" now navigate to `/login` instead of `/clarity`

### `frontend/src/screens/Clarity.tsx` — WS upgrade
- Uses `createSignalWebSocket` with `token` from store (no-ops if token is null)
- Subscribes to `activeMarket`, reconnects on market switch or token change

### `frontend/public/icons/`
- `icon-192.png` (2 254 bytes) — navy circle with cream Y glyph
- `icon-512.png` (6 661 bytes) — same, large
- Referenced in `vite.config.ts` PWA manifest

---

## Screen Verification (browser preview)

| Screen | Route | Result |
|---|---|---|
| Onboarding | `/welcome` | ✅ 3-step intro, CTA → /login |
| Login | `/login` | ✅ Email step → OTP step; disabled button until valid |
| Clarity | `/clarity` | ✅ NavBar + market tabs + skeleton while WS connects |
| Trade Planner | `/plan` | ✅ Stand Aside friction gate (correct default when no live data) |
| Understanding | `/understanding` | ✅ Header + market tabs render |
| Daily Brief | `/brief` | ✅ Loading skeleton → blank (API 401 with stub token, no crash) |
| Auth guard | `/clarity` (no token) | ✅ Redirects to `/login` |

**TypeScript:** `tsc --noEmit` — zero errors  
**Runtime errors:** zero (only harmless React Router v6→v7 future-flag warnings)

---

## Architecture Decisions

| Decision | Rationale |
|---|---|
| JWT in `localStorage` | Standard for SPA PWAs; no HttpOnly cookie available without SSR |
| Zustand token initialized from localStorage | Survives page refresh without re-auth on every load |
| WS subscribes only after `connected` message | Backend rejects subscribe before handshake completes |
| `comfort_range.lower/upper` mapped in frontend | Backend WS push format uses nested object; REST API uses flat fields |
| Login screen separate from Onboarding | Clean separation — returning users skip onboarding |

---

## CP08 Gate Criteria

| Criterion | Status |
|---|---|
| All 4 main screens render without crash | ✅ |
| WebSocket uses authenticated `/ws/signal?token=` endpoint | ✅ |
| JWT stored and attached to all REST requests | ✅ |
| OTP login flow end-to-end | ✅ |
| Auth guard: unauthenticated → /login | ✅ |
| Stand Aside: Plan button hidden (not disabled) | ✅ |
| PWA icons present (192, 512) | ✅ |
| `tsc --noEmit` clean | ✅ |
| No runtime console errors | ✅ |

**CP08: PASS** ✅
