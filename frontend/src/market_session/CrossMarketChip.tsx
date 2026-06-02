/**
 * Cross-market alignment chip — always visible.
 *
 * Shows whether NIFTY/BANKNIFTY/SENSEX are aligned, partially aligned,
 * diverging, or mixed.  Tap to see the per-market breakdown in a tooltip.
 *
 * Refreshes every 60s — alignment moves on a 10-15 minute scale (same
 * cadence as the displayed signal layer).
 */
import { useQuery } from '@tanstack/react-query'
import { yugApi } from '@/lib/api'
import type { AlignmentKind } from '@/lib/types'

const KIND_COLORS: Record<AlignmentKind, { bg: string; text: string; icon: string }> = {
  ALIGNED:   { bg: '#EEF5FA', text: '#0A1931', icon: '◉' },
  PARTIAL:   { bg: '#ECF4FA', text: '#4A7FA7', icon: '◐' },
  DIVERGING: { bg: '#E4EFF7', text: '#1A3D63', icon: '◑' },
  MIXED:     { bg: '#F6FAFD', text: '#1A3D63', icon: '○' },
}

export function CrossMarketChip() {
  const { data, isLoading } = useQuery({
    queryKey: ['market-alignment'],
    queryFn: yugApi.getMarketAlignment,
    staleTime: 60_000,
    refetchInterval: 60_000,
    retry: 1,
  })

  if (isLoading || !data) return null

  const v = KIND_COLORS[data.kind] ?? KIND_COLORS.MIXED

  return (
    <span
      className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full font-sans text-xs tabular-nums"
      style={{ backgroundColor: v.bg, color: v.text }}
      title={data.detail}
    >
      <span aria-hidden style={{ fontSize: '0.75rem' }}>{v.icon}</span>
      <span className="font-medium">{data.label}</span>
    </span>
  )
}
