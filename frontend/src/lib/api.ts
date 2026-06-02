import axios from 'axios'
import type {
  BriefData, ClarityData, MarketAlignment, MarketClockInfo, Market,
  OptionChoice, PlanData, PlanPreview, UMSVData, UnderstandingData, UserProfileData,
} from './types'

// ── Auth token helpers ────────────────────────────────────────────────────────

const TOKEN_KEY = 'yug_token'
const REFRESH_TOKEN_KEY = 'yug_refresh_token'
export const AUTH_INVALID_EVENT = 'yug:auth-invalid'

export function getStoredToken(): string | null {
  return localStorage.getItem(TOKEN_KEY)
}

export function getStoredRefreshToken(): string | null {
  return localStorage.getItem(REFRESH_TOKEN_KEY)
}

export function storeToken(token: string, refreshToken?: string): void {
  localStorage.setItem(TOKEN_KEY, token)
  if (refreshToken) {
    localStorage.setItem(REFRESH_TOKEN_KEY, refreshToken)
  }
}

export function clearStoredToken(): void {
  localStorage.removeItem(TOKEN_KEY)
  localStorage.removeItem(REFRESH_TOKEN_KEY)
}

// ── Axios instance ─────────────────────────────────────────────────────────────

// When deployed, frontend (yug.app) and backend (api.yug.app) live on different
// origins. VITE_API_BASE_URL is the backend root (e.g. "https://api.yug.app");
// "/api/v1" is appended here. In local dev we leave it relative so Vite's proxy
// (vite.config.ts) can forward to the local backend.
const _apiBase = import.meta.env.DEV
  ? ''
  : (import.meta.env.VITE_API_BASE_URL ?? '').replace(/\/$/, '')

const api = axios.create({
  baseURL: `${_apiBase}/api/v1`,
  timeout: 10_000,
})

// Attach JWT on every request
api.interceptors.request.use((config) => {
  const token = getStoredToken()
  if (token) {
    config.headers.Authorization = `Bearer ${token}`
  }
  return config
})

// 401 → clear stored token + bounce to /login.  Prevents stale-token loops
// where React Query keeps retrying with a bad JWT.  The /auth/* endpoints
// are exempt — they handle their own errors.
api.interceptors.response.use(
  (response) => response,
  (error) => {
    const status = error?.response?.status
    const url: string = error?.config?.url ?? ''
    const isAuthRoute = url.startsWith('/auth/')
    if (status === 401 && !isAuthRoute) {
      clearStoredToken()
      if (typeof window !== 'undefined') {
        window.dispatchEvent(new Event(AUTH_INVALID_EVENT))
      }
      // Only redirect if we're not already on a login-flow page
      const path = window.location.pathname
      if (!/^\/(login|signup|welcome|forgot-password)/.test(path)) {
        window.location.replace('/login')
      }
    }
    return Promise.reject(error)
  },
)

// ── Auth API ──────────────────────────────────────────────────────────────────
//
// Signup issues tokens immediately on success.

export type TokenPair = {
  access_token: string
  refresh_token: string
  token_type: string
  expires_in: number
}

export type SignupRequest = {
  full_name?: string
  email: string
  phone_number?: string
  password: string
}

export type SignupResponsePayload = TokenPair

export type SignupResponse = {
  status: number
  data: SignupResponsePayload
}

export type UserProfileUpdateRequest = {
  full_name?: string
  email?: string
  phone_number?: string
}

export function isTokenPair(value: unknown): value is TokenPair {
  if (!value || typeof value !== 'object') return false
  const candidate = value as Partial<TokenPair>
  return (
    typeof candidate.access_token === 'string'
    && candidate.access_token.length > 0
    && typeof candidate.refresh_token === 'string'
    && candidate.refresh_token.length > 0
  )
}

export const authApi = {
  /**
   * Signup.
   * Success response: full TokenPair — log in immediately.
   */
  signup: (body: SignupRequest) =>
    api.post<SignupResponsePayload>(
      '/auth/signup', body,
    ).then((response) => ({
      status: response.status,
      data: response.data,
    })),
  // Password login → issues tokens
  login: (email: string, password: string) =>
    api.post<TokenPair>('/auth/login', { email, password }).then(r => r.data),

  forgotPassword: (email: string) =>
    api.post<{ message: string; ttl_seconds: number }>(
      '/auth/forgot-password', { email },
    ).then(r => r.data),

  resetPassword: (email: string, otp: string, newPassword: string) =>
    api.post<TokenPair>(
      '/auth/reset-password',
      { email, otp, new_password: newPassword },
    ).then(r => r.data),

  // Refresh tokens
  refreshToken: (refreshToken: string) =>
    api.post<TokenPair>(
      '/auth/refresh', { refresh_token: refreshToken },
    ).then(r => r.data),

  // Logout
  logout: (refreshToken: string) =>
    api.post('/auth/logout', { refresh_token: refreshToken }).then(r => r.data),

  getCurrentUser: () =>
    api.get<UserProfileData>('/user/me').then(r => r.data),

  updateCurrentUser: (body: UserProfileUpdateRequest) =>
    api.patch<UserProfileData>('/user/me', body).then(r => r.data),
}

// ── Data API ──────────────────────────────────────────────────────────────────

export const yugApi = {
  // Market Clock — single source of truth for session state
  // No auth required.  Cached client-side.
  getMarketClock: () =>
    api.get<MarketClockInfo>('/market/clock').then(r => r.data),

  // CP5: cross-market alignment
  getMarketAlignment: () =>
    api.get<MarketAlignment>('/market/alignment').then(r => r.data),

  // Daily Brief — yesterday recap + today's prep
  getBrief: () =>
    api.get<BriefData>('/brief').then(r => r.data),

  // Clarity — intraday journey + alternative scenario
  getClarity: (market: Market) =>
    api.get<ClarityData>(`/clarity/${market}`).then(r => r.data),

  // Trade Planner — simple
  getPlan: (market: Market) =>
    api.get<PlanData>(`/plan/${market}`).then(r => r.data),

  previewPlan: (market: Market, choice: OptionChoice, capital?: number) =>
    api.post<PlanPreview>(`/plan/${market}/preview`, {
      choice, capital_at_risk: capital ?? null,
    }).then(r => r.data),

  // Understanding — Greeks + terms in plain English
  getUnderstanding: (market: Market) =>
    api.get<UnderstandingData>(`/understanding/${market}`).then(r => r.data),

  // Raw signal (still available — used by WS handlers + cross-market view)
  getSignal: (market: Market) =>
    api.get<UMSVData>(`/signal/${market}`).then(r => r.data),

  getAlignment: () =>
    api.get('/signal').then(r => r.data),
}

// ── WebSocket with subscription protocol ─────────────────────────────────────

// Maps the WS push payload to UMSVData shape
function _mapWsPush(msg: Record<string, unknown>): UMSVData {
  const range = msg['comfort_range'] as { lower: number; upper: number } | undefined
  return {
    market_id: msg['market_id'] as Market,
    display_name: (msg['display_name'] as string) ?? '',
    timestamp_ms: (msg['timestamp_ms'] as number) ?? 0,
    signal_state: msg['signal_state'] as UMSVData['signal_state'],
    signal_strength_bucket: (msg['signal_strength_bucket'] as UMSVData['signal_strength_bucket']) ?? 'UNCLEAR',
    strength_dots: (msg['strength_dots'] as number) ?? 0,
    conviction_streak_days: (msg['conviction_streak_days'] as number) ?? 0,
    spot: (msg['spot'] as number) ?? 0,
    spot_change_pct: (msg['spot_change_pct'] as number) ?? 0,
    comfort_range_low: range?.lower ?? (msg['comfort_range_low'] as number) ?? 0,
    comfort_range_high: range?.upper ?? (msg['comfort_range_high'] as number) ?? 0,
    why_bullets: (msg['why_bullets'] as string[]) ?? [],
    best_approach: (msg['best_approach'] as string) ?? '',
    vol_regime_label: (msg['vol_regime_label'] as string) ?? '',
    data_flags: (msg['data_flags'] as Record<string, boolean | string | number | null | undefined>) ?? {},
    is_stub: (msg['is_stub'] as boolean) ?? false,
  }
}

// ── Admin API (CP6.5: Dhan token rotation) ───────────────────────────────────

export type DhanTokenStatus = {
  source: 'redis' | 'env_bootstrap' | 'missing'
  ttl_remaining_sec: number
  set_at_ts: number | null
  set_by: string | null
  env_fallback_available: boolean
}

export const adminApi = {
  getDhanTokenStatus: () =>
    api.get<DhanTokenStatus>('/admin/dhan/token/status').then(r => r.data),

  rotateDhanToken: (token: string) =>
    api.post<{
      rotated: boolean
      reconnect_triggered: boolean
      status: DhanTokenStatus
    }>('/admin/dhan/token', { token }).then(r => r.data),
}

export function createSignalWebSocket(
  market: Market,
  token: string,
  onMessage: (data: UMSVData) => void,
  onStateChange?: (connected: boolean) => void,
): () => void {
  let ws: WebSocket | null = null
  let reconnectTimer: ReturnType<typeof setTimeout> | null = null
  let active = true
  let heartbeatTimer: ReturnType<typeof setInterval> | null = null

  function connect() {
    // In deployed setups, use the API base URL's host for WebSocket.
    // In dev (no VITE_API_BASE_URL), fall back to current page host so the
    // Vite proxy can forward to the local backend.
    let wsBase: string
    if (_apiBase) {
      wsBase = _apiBase.replace(/^http/, 'ws')
    } else {
      const protocol = window.location.protocol === 'https:' ? 'wss' : 'ws'
      wsBase = `${protocol}://${window.location.host}`
    }
    ws = new WebSocket(`${wsBase}/ws/signal?token=${token}`)

    ws.onopen = () => {
      // no-op — wait for server's "connected" message before subscribing
    }

    ws.onmessage = (event) => {
      try {
        const msg = JSON.parse(event.data as string) as Record<string, unknown>
        const type = msg['type'] as string

        if (type === 'connected') {
          onStateChange?.(true)
          ws?.send(JSON.stringify({ action: 'subscribe', markets: [market] }))
          // Heartbeat every 25s (server expects pong within 30s)
          heartbeatTimer = setInterval(() => {
            ws?.send(JSON.stringify({ action: 'ping' }))
          }, 25_000)
        } else if (type === 'umsv_update') {
          onMessage(_mapWsPush(msg))
        } else if (type === 'pong') {
          // heartbeat ack — ignore
        } else if (type === 'error') {
          console.warn('[Yug WS] server error:', msg['message'])
        }
      } catch {
        // ignore malformed messages
      }
    }

    ws.onclose = () => {
      if (heartbeatTimer) { clearInterval(heartbeatTimer); heartbeatTimer = null }
      onStateChange?.(false)
      if (active) {
        reconnectTimer = setTimeout(connect, 3000)
      }
    }

    ws.onerror = () => {
      ws?.close()
    }
  }

  connect()

  return () => {
    active = false
    if (reconnectTimer) clearTimeout(reconnectTimer)
    if (heartbeatTimer) clearInterval(heartbeatTimer)
    ws?.close()
  }
}
