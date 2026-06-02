/**
 * Transition banner — calm, in-flow announcement of the most-recent
 * stable-signal state change.
 *
 * Design intent (per product directive): "State changes feel like events,
 * not flickers."  The banner sits below the state card on Clarity, shows
 * the last transition's from/to/duration/reason, and self-dismisses after
 * a few minutes (or when manually closed).
 *
 * Backed by an admin-scoped endpoint, so this component is rendered only
 * when the user has access.  If the call fails, the banner stays hidden —
 * never blocks the screen.
 */
import { useState } from 'react'
import type { SignalTransitionEntry } from '@/lib/types'

interface Props {
  transition: SignalTransitionEntry | null
}

const STATE_COLORS: Record<string, string> = {
  BULLISH:     '#0A1931',
  BEARISH:     '#1A3D63',
  NEUTRAL:     '#4A7FA7',
  STAND_ASIDE: '#1A3D63',
}

export function TransitionBanner({ transition }: Props) {
  const [dismissed, setDismissed] = useState(false)

  if (!transition || dismissed) return null

  // Hide silently after 30 minutes — the event has been seen
  const ageMinutes = (Date.now() / 1000 - transition.ts) / 60
  if (ageMinutes > 30) return null

  const fromColor = STATE_COLORS[transition.from] ?? '#1A3D63'
  const toColor   = STATE_COLORS[transition.to]   ?? '#1A3D63'

  return (
    <div className="mb-6 rounded-xl border border-panel-border bg-white p-4 animate-slide-up">
      <div className="flex items-baseline justify-between gap-3 mb-2">
        <p className="font-sans text-xs font-semibold uppercase tracking-widest text-text-secondary">
          State change · {formatTime(transition.ts_iso)}
        </p>
        <button
          onClick={() => setDismissed(true)}
          className="font-sans text-xs text-text-secondary hover:text-ink transition-colors"
          aria-label="Dismiss"
        >
          ×
        </button>
      </div>

      <p className="font-serif text-sm text-ink leading-relaxed mb-2">
        Yug now sees{' '}
        <span style={{ color: toColor, fontWeight: 600 }}>
          {transition.to.replace('_', ' ')}
        </span>{' '}
        — held{' '}
        <span style={{ color: fromColor, fontWeight: 500 }}>
          {transition.from.replace('_', ' ')}
        </span>{' '}
        for {formatDuration(transition.held_seconds)}.
      </p>

      <p className="font-sans text-xs text-text-secondary leading-relaxed">
        {transition.reason}
      </p>

      <p className="font-sans text-[10px] text-text-secondary opacity-70 mt-2 italic">
        Conviction at change: {Math.round(transition.bias_confidence * 100)}%
      </p>
    </div>
  )
}

function formatTime(iso: string): string {
  try {
    return new Date(iso).toLocaleTimeString('en-IN', {
      hour: '2-digit', minute: '2-digit', hour12: false,
      timeZone: 'Asia/Kolkata',
    }) + ' IST'
  } catch {
    return iso
  }
}

function formatDuration(seconds: number): string {
  if (seconds < 60) return `${seconds}s`
  const m = Math.floor(seconds / 60)
  if (m < 60) return `${m} min`
  const h = Math.floor(m / 60)
  const rem = m % 60
  return `${h}h ${rem}m`
}
