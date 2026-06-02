/**
 * Always-visible chip in the header that tells the user the current session
 * state at a glance.  Goes next to the brand mark in the NavBar.
 *
 * Visual language:
 *   ● Live · 11:42 IST            (green)
 *   ⏸ Calibrating · 9:23          (amber)
 *   ⏱ Closed · Friday 15:30       (grey)
 *   ▶ Opens Mon 9:15              (blue)
 *   🛑 Halted at 11:42            (red)
 *   ⚠ Feed issue                  (red)
 */
import type { SessionStateName } from '@/lib/types'
import { useMarketSession } from './MarketSessionProvider'

interface ChipVisual {
  icon: string
  color: string   // hex
  bg: string
}

const VISUALS: Record<SessionStateName, ChipVisual> = {
  LIVE:             { icon: '●',  color: '#0A1931', bg: '#EEF5FA' },
  CLOSING_HOUR:     { icon: '●',  color: '#4A7FA7', bg: '#ECF4FA' },
  CALIBRATING:      { icon: '⏸',  color: '#4A7FA7', bg: '#ECF4FA' },
  PRE_OPEN:         { icon: '▶',  color: '#1A3D63', bg: '#E4EFF7' },
  POST_CLOSE:       { icon: '⏱',  color: '#1A3D63', bg: '#F6FAFD' },
  EVENING_DIGEST:   { icon: '⏱',  color: '#1A3D63', bg: '#F6FAFD' },
  OFF_HOURS:        { icon: '⏱',  color: '#1A3D63', bg: '#F6FAFD' },
  WEEKEND:          { icon: '⏱',  color: '#1A3D63', bg: '#F6FAFD' },
  HOLIDAY:          { icon: '⏱',  color: '#1A3D63', bg: '#F6FAFD' },
  EVENT_BLACKOUT:   { icon: '⚠',  color: '#1A3D63', bg: '#E4EFF7' },
  FEED_UNAVAILABLE: { icon: '⚠',  color: '#1A3D63', bg: '#E4EFF7' },
  HALTED:           { icon: '🛑', color: '#1A3D63', bg: '#E4EFF7' },
}

function shortLabel(state: SessionStateName, fullLabel: string, nextOpenLabel: string | null): string {
  switch (state) {
    case 'LIVE':         return 'Live'
    case 'CLOSING_HOUR': return 'Final hour'
    case 'CALIBRATING':  return 'Calibrating'
    case 'PRE_OPEN':     return 'Pre-open · 9:15 IST'
    case 'POST_CLOSE':
    case 'EVENING_DIGEST':
    case 'OFF_HOURS':    return nextOpenLabel ? `Opens ${nextOpenLabel}` : 'Closed'
    case 'WEEKEND':      return nextOpenLabel ? `Opens ${nextOpenLabel}` : 'Weekend'
    case 'HOLIDAY':      return nextOpenLabel ? `Opens ${nextOpenLabel}` : 'Holiday'
    default:             return fullLabel
  }
}

export function MarketClockChip() {
  const { clock, isLoading } = useMarketSession()

  if (isLoading || !clock) {
    return (
      <span className="inline-flex items-center gap-1.5 px-2 py-1 rounded-full bg-paper-soft text-text-secondary font-sans text-xs">
        <span className="opacity-60">··</span>
        <span>Loading…</span>
      </span>
    )
  }

  const v = VISUALS[clock.state] ?? VISUALS.OFF_HOURS
  const label = shortLabel(clock.state, clock.state_label, clock.next_open_label)

  return (
    <span
      className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full font-sans text-xs tabular-nums"
      style={{ backgroundColor: v.bg, color: v.color }}
      title={clock.state_label}
    >
      <span aria-hidden style={{ fontSize: '0.7rem' }}>{v.icon}</span>
      <span className="font-medium">{label}</span>
    </span>
  )
}
