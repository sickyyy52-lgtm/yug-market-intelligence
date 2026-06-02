/**
 * Confidence badge — a small calm percentage next to the signal state.
 *
 * Visual rule: confidence is FELT, not loud.  Above ~70% it stays muted;
 * below 50% it shifts color to subtly signal weakening conviction —
 * gentler than a state flip.
 */
import type { SignalState } from '@/lib/types'

interface Props {
  confidence: number          // 0..1
  confidence_label?: string   // "High" / "Solid" / etc
  state?: SignalState         // for colour theming
}

export function ConfidenceBadge({ confidence, confidence_label, state }: Props) {
  const pct = Math.round(confidence * 100)
  const visual = pickVisual(confidence, state)

  return (
    <span
      className="inline-flex items-baseline gap-1 font-sans text-xs"
      title={confidence_label ? `${confidence_label} conviction` : undefined}
    >
      <span
        className="inline-block w-1.5 h-1.5 rounded-full"
        style={{ backgroundColor: visual.dot }}
      />
      <span className="tabular-nums" style={{ color: visual.text }}>
        {pct}% conviction
      </span>
    </span>
  )
}

function pickVisual(conf: number, state?: SignalState) {
  // When confidence is low, soften the dot regardless of state
  if (conf < 0.45) return { dot: '#1A3D63', text: '#1A3D63' }
  if (conf < 0.65) return { dot: '#4A7FA7', text: '#1A3D63' }
  // Solid+ — pick a colour aligned with the state
  if (state === 'BULLISH') return { dot: '#0A1931', text: '#0A1931' }
  if (state === 'BEARISH') return { dot: '#1A3D63', text: '#1A3D63' }
  if (state === 'NEUTRAL') return { dot: '#4A7FA7', text: '#4A7FA7' }
  return { dot: '#1A3D63', text: '#1A3D63' }
}
