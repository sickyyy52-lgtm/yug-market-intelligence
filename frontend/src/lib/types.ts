// ── Market session (CP1) ─────────────────────────────────────────────────────

export type SessionStateName =
  | 'PRE_OPEN'
  | 'CALIBRATING'
  | 'LIVE'
  | 'CLOSING_HOUR'
  | 'POST_CLOSE'
  | 'EVENING_DIGEST'
  | 'OFF_HOURS'
  | 'WEEKEND'
  | 'HOLIDAY'
  | 'EVENT_BLACKOUT'
  | 'FEED_UNAVAILABLE'
  | 'HALTED'

export interface MarketBlackoutInfo {
  event_name: string
  category: string         // "RBI" | "FED" | "BUDGET"
  event_ts: string
  starts_at: string
  ends_at: string
}

export interface MarketUpcomingEvent {
  event_name: string
  category: string
  event_ts: string
  minutes_until: number
}

export interface MarketClockInfo {
  now_ist: string
  state: SessionStateName
  state_label: string
  is_live_facing: boolean
  allows_writes: boolean
  is_trading_day: boolean
  trading_day: string | null
  next_open_ist: string | null
  next_open_label: string | null
  next_event_label: string
  last_close_ist: string | null
  holiday_name: string | null
  blackout?: MarketBlackoutInfo | null
  upcoming_event?: MarketUpcomingEvent | null
}

export interface UserProfileData {
  user_id: string
  email: string
  full_name: string
  phone_number: string | null
  tier: 'beta' | 'free' | 'pro' | 'institutional'
  scope: string[]
  preferences: {
    default_market: string
    notifications_enabled: boolean
    notification_time: string
  }
  created_at: string
  last_login: string
  is_admin: boolean
}

// ── CP5: cross-market alignment ─────────────────────────────────────────────

export type AlignmentKind = 'ALIGNED' | 'PARTIAL' | 'DIVERGING' | 'MIXED'

export interface MarketAlignment {
  kind: AlignmentKind
  label: string
  detail: string
  per_market: Record<string, SignalState>
}

// ── CP5: signal transition (for the TransitionCard) ─────────────────────────

export interface SignalTransitionEntry {
  ts: number
  ts_iso: string
  from: string
  to: string
  held_seconds: number
  raw_state: string
  candidate_age_s: number
  bias_confidence: number
  instability: number
  market_state: string
  reason: string
  session_id: string
}

export type ClarityMode = 'live' | 'closed' | 'calibrating' | 'frozen'
export type PlannerMode = 'active' | 'offline' | 'calibrating' | 'recap'

export type SignalState = 'BULLISH' | 'BEARISH' | 'NEUTRAL' | 'STAND_ASIDE'
export type StrengthBucket = 'VERY_STRONG' | 'STRONG' | 'MODERATE' | 'WEAK' | 'UNCLEAR'
export type Market = 'NIFTY_INDEX' | 'BANKNIFTY_INDEX' | 'SENSEX_INDEX'

export const MARKET_LABELS: Record<Market, string> = {
  NIFTY_INDEX: 'NIFTY',
  BANKNIFTY_INDEX: 'BANKNIFTY',
  SENSEX_INDEX: 'SENSEX',
}

export interface UMSVData {
  market_id: Market
  display_name: string
  timestamp_ms: number
  signal_state: SignalState
  signal_strength_bucket: StrengthBucket | number
  strength_dots: number
  conviction_streak_days: number
  spot: number
  spot_change_pct: number
  comfort_range_low: number
  comfort_range_high: number
  why_bullets: string[]
  best_approach: string
  vol_regime_label: string
  data_flags: Record<string, boolean | string | number | null | undefined>
  is_stub?: boolean
  stability?: {
    stable_for_seconds: number
    stable_for_label: string
    is_locked: boolean
    raw_state: string
    candidate_state: string | null
    candidate_age_sec: number
  }
}

// ── Daily Brief — CP3 union shape (weekday | weekend | first-run) ────────────

export interface BriefWeekdayData {
  mode: 'weekday'
  greeting: string
  date_label: string
  session_label: string
  data_freshness: 'live' | 'first_day'
  yesterday: {
    date_label: string
    closes: Array<{ market: string; close: number; change_pct: number }>
    story: string[]
    moments: Array<{ time: string; note?: string; market?: string }>
    yug_read_vs_reality: { yug_read: string; outcome: string; summary: string }
  } | null
  while_you_slept: Array<{ label: string; value: string; note?: string | null }>
  today_setup: {
    headline: string
    summary: string
    first_read_label: string
    calendar: Array<{ time: string; event: string; impact: string }>
  }
  first_run_message?: string
  captured_at_ts?: number
}

export interface BriefWeekendData {
  mode: 'weekend'
  greeting: string
  date_label: string
  session_label: string
  data_freshness: 'frozen' | 'unavailable'
  next_open_label: string | null
  week?: {
    week_start: string
    week_end: string
    table: Array<{
      market: string
      open_monday: number
      close_friday: number
      high_week: number
      low_week: number
      change_pct: number
      held_days: number
      missed_days: number
      total_days: number
    }>
    story: string[]
    moments: Array<{ time: string; note: string }>
  }
  next_week_calendar?: Array<{ day: string; events: string[] }>
  message?: string
  captured_at_ts?: number
}

// ── News headline (shared by weekday + weekend briefs) ──────────────────────

export interface NewsHeadline {
  title: string
  url: string
  source: string
  published_iso: string
  summary: string
}

// Both brief shapes may carry today's RSS news (added in news_rss wiring)
export interface BriefNewsExtras {
  news_headlines?: NewsHeadline[]
  news_date_iso?: string
}

export type BriefData =
  | (BriefWeekdayData & BriefNewsExtras)
  | (BriefWeekendData & BriefNewsExtras)

// ── Clarity — intraday journey ───────────────────────────────────────────────

export interface ClarityJourneyStep {
  window: string
  expected_band: { low: number; high: number }
  note: string
}

// Live clarity response (mode='live')
export interface ClarityLiveData {
  mode: 'live'
  market_id: Market
  display_name: string
  timestamp_ms: number
  session_state: SessionStateName
  current: {
    signal_state: SignalState
    strength_dots: number
    spot: number
    spot_change_pct: number
    vol_regime_label: string
    stable_for_label: string
    confidence?: number
    confidence_label?: string | null
  }
  comfort_range: { low: number; high: number; width_pct: number }
  journey: {
    primary_state: SignalState
    summary: string
    path: ClarityJourneyStep[]
  }
  alternative: {
    trigger: string
    if_then_state: SignalState
    note: string
  }
  why: string[]
  best_approach: string
  last_transition?: SignalTransitionEntry | null
}

export interface ClarityClosedData {
  mode: 'closed'
  market_id: Market
  display_name: string
  session_state: SessionStateName
  state_label: string
  next_open_label: string | null
  last_close_ist: string | null
  last_read: {
    signal_state: SignalState
    strength_dots: number
    spot: number
    comfort_range_low: number
    comfort_range_high: number
    captured_at: number
  } | null
  message: string
}

export interface ClarityCalibratingData {
  mode: 'calibrating'
  market_id: Market
  display_name: string
  session_state: SessionStateName
  state_label: string
  message: string
  next_event_label: string
}

export interface ClarityFrozenData {
  mode: 'frozen'
  market_id: Market
  display_name: string
  session_state: SessionStateName
  state_label: string
  today_final: {
    signal_state: SignalState
    strength_dots: number
    spot: number
    spot_change_pct: number
    comfort_range_low: number
    comfort_range_high: number
    captured_at: number
  }
  why: string[]
  best_approach: string
  next_open_label: string | null
  message: string
}

export interface ClarityFeedUnavailableData {
  mode: 'feed_unavailable'
  market_id: Market
  display_name?: string
  session_state?: SessionStateName
  session_label?: string
  message: string
  timestamp_ms?: number
}

export type ClarityData =
  | ClarityLiveData
  | ClarityClosedData
  | ClarityCalibratingData
  | ClarityFrozenData
  | ClarityFeedUnavailableData

// ── Trade Planner ────────────────────────────────────────────────────────────

export type OptionChoice = 'BUY_CALL' | 'BUY_PUT' | 'RANGE_PLAY' | 'STAY_OUT'

export interface ChoiceCard {
  choice: OptionChoice
  label: string
  fit_score: number          // 1–5
  fit_label: string
  risk_scale: number         // 1–5
  risk_label: string
  how_it_fits_today: string
  where_to_be_careful: string[]
}

export interface PlanActiveData {
  mode: 'active'
  market: Market
  today_state: SignalState
  today_label: string
  vol_regime: string
  comfort_range: { low: number; high: number }
  headline: string
  choices: ChoiceCard[]
  self_check: string
  session_state: SessionStateName
}

export interface PlanOfflineData {
  mode: 'offline' | 'calibrating' | 'recap'
  market: Market
  session_state: SessionStateName
  state_label: string
  message: string
  next_open_label: string | null
}

export type PlanData = PlanActiveData | PlanOfflineData

export interface PlanPreview {
  market: Market
  choice: OptionChoice
  today_state: SignalState
  verdict: ChoiceCard
  sizing_note: string | null
  opinion: string
  watch_outs: string[]
}

// ── Understanding ────────────────────────────────────────────────────────────

export type DataProvenance =
  | 'live'
  | 'as_of_close'
  | 'last_seen_friday'
  | 'synthesized'
  | 'unavailable'

export interface GlossaryEntry {
  term: string
  today_value: string
  plain: string
  today_means: string
  provenance?: DataProvenance
  provenance_label?: string
}

export interface ConceptOfWeek {
  title: string
  summary: string
  explanation: string[]
  takeaway: string
}

export interface GreeksSnapshotData {
  atm_strike: number
  delta_call: number
  delta_put: number
  gamma: number
  theta_per_day: number
  vega: number
  atm_call_premium: number
  atm_put_premium: number
  iv_used_pct: number
  days_to_expiry: number
  source: string
}

export interface DailyInsight {
  headline: string
  what_today: string[]
  what_to_watch: string[]
  concept: { title: string; body: string }
  source: 'gemini_locked' | 'static_fallback'
  generated_at?: number
  day_iso?: string
}

export interface UnderstandingData {
  market: Market
  market_display?: string
  today_state: SignalState
  vol_regime: string
  session_state?: SessionStateName
  provenance?: DataProvenance
  provenance_label?: string
  last_updated_ts?: number
  headline: string
  behaviours: Array<{ title: string; plain: string; why_it_matters: string }>
  glossary: GlossaryEntry[]
  greeks_snapshot?: GreeksSnapshotData
  concept_of_week?: ConceptOfWeek | null
  daily_insight?: DailyInsight | null
  read_time_seconds: number
}

// ── State colors (unchanged) ─────────────────────────────────────────────────

export const STATE_COLORS: Record<SignalState, { text: string; bg: string; label: string }> = {
  BULLISH:     { text: '#0A1931', bg: '#EEF5FA', label: 'BULLISH' },
  BEARISH:     { text: '#1A3D63', bg: '#E4EFF7', label: 'BEARISH' },
  NEUTRAL:     { text: '#4A7FA7', bg: '#ECF4FA', label: 'NEUTRAL' },
  STAND_ASIDE: { text: '#1A3D63', bg: '#F6FAFD', label: 'STAND ASIDE' },
}
