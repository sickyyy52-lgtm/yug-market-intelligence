import { useQuery } from '@tanstack/react-query'
import { useYugStore } from '@/store'
import { yugApi } from '@/lib/api'
import { STATE_COLORS, type SignalState, type ClarityData } from '@/lib/types'
import { MarketTabs } from '@/components/ui/MarketTabs'
import { StrengthBar } from '@/components/ui/StrengthBar'
import { Skeleton } from '@/components/ui/Skeleton'
import { ConfidenceBadge } from '@/components/ui/ConfidenceBadge'
import { TransitionBanner } from '@/components/ui/TransitionBanner'
import { ModeShell, useMarketSession } from '@/market_session'

export function Clarity() {
  const { activeMarket } = useYugStore()
  const { clock } = useMarketSession()

  const { data, isLoading, isError, error, refetch } = useQuery({
    queryKey: ['clarity', activeMarket],
    queryFn: () => yugApi.getClarity(activeMarket),
    staleTime: 60 * 1000,
    refetchInterval: 60 * 1000,
    retry: 1,
  })

  if (isLoading) {
    return (
      <div className="max-w-content mx-auto px-0 py-6 sm:px-1 lg:py-8 space-y-6">
        <MarketTabs />
        <Skeleton className="h-12 w-48" />
        <Skeleton className="h-8 w-32" />
        <Skeleton className="h-24 w-full" />
        <Skeleton className="h-32 w-full" />
      </div>
    )
  }

  if (isError || !data) {
    return (
      <div className="max-w-content mx-auto px-0 py-12 text-center lg:py-16">
        <p className="font-serif text-base text-ink mb-2">Clarity is calibrating.</p>
        <p className="font-sans text-xs text-text-secondary mb-6">
          {(error as Error | undefined)?.message ?? 'Will retry shortly.'}
        </p>
        <button onClick={() => refetch()} className="btn-primary">Retry</button>
      </div>
    )
  }

  // ── Feed unavailable — no fake data, just an honest message ────────────
  if (data.mode === 'feed_unavailable') {
    return (
      <div className="max-w-content mx-auto px-0 pt-4 lg:pt-8">
        <MarketTabs />
        <div className="mt-12 rounded-2xl border border-border-subtle p-8 text-center bg-paper-soft">
          <p className="font-serif text-lg text-ink mb-3">Feed unavailable</p>
          <p className="font-sans text-sm text-text-secondary leading-relaxed max-w-md mx-auto">
            {data.message}
          </p>
        </div>
      </div>
    )
  }

  // ── Session-aware mode shells ──────────────────────────────────────────
  if (data.mode === 'closed' || data.mode === 'calibrating') {
    return (
      <div className="max-w-content mx-auto px-0 pt-4 lg:pt-8">
        <MarketTabs />
        {clock && <ModeShell screen="clarity" clock={clock} />}
        {data.mode === 'closed' && data.last_read && (
          <LastReadCard data={data} />
        )}
      </div>
    )
  }

  if (data.mode === 'frozen') {
    return <FrozenScreen data={data} />
  }

  // ── LIVE mode ───────────────────────────────────────────────────────────
  return <LiveClarity data={data} />
}

// ─────────────────────────────────────────────────────────────────────────────
// Sub-components
// ─────────────────────────────────────────────────────────────────────────────

function LastReadCard({ data }: { data: Extract<ClarityData, { mode: 'closed' }> }) {
  if (!data.last_read) return null
  const state = data.last_read.signal_state as SignalState
  const colors = STATE_COLORS[state]
  return (
      <div className="max-w-content mx-auto px-0 pb-8 lg:pb-10">
      <h2 className="font-sans text-xs font-semibold uppercase tracking-widest text-text-secondary mb-3">
        Last read — {data.display_name}
      </h2>
      <div className="rounded-xl border border-border-subtle p-5">
        <div className="flex items-center justify-between mb-2">
          <span className="font-serif text-lg font-semibold" style={{ color: colors.text }}>
            {colors.label}
          </span>
          <span className="font-sans text-xs text-text-secondary tabular-nums">
            {data.last_read.spot.toLocaleString('en-IN')}
          </span>
        </div>
        <p className="font-sans text-xs text-text-secondary">
          Comfort range:{' '}
          {data.last_read.comfort_range_low.toLocaleString('en-IN')} – {data.last_read.comfort_range_high.toLocaleString('en-IN')}
        </p>
      </div>
    </div>
  )
}

function FrozenScreen({ data }: { data: Extract<ClarityData, { mode: 'frozen' }> }) {
  const t = data.today_final
  const state = t.signal_state as SignalState
  const colors = STATE_COLORS[state]
  return (
    <div className="max-w-content mx-auto px-0 py-6 animate-fade-in lg:py-8">
      <div className="mb-6"><MarketTabs /></div>

      <p className="font-sans text-xs font-semibold uppercase tracking-widest text-text-secondary mb-2">
        Today's final read · {data.display_name}
      </p>
      <h1 className="font-serif text-3xl font-bold mb-3" style={{ color: colors.text }}>
        {colors.label}
      </h1>
      <p className="font-sans text-sm text-text-secondary mb-4">
        Closed at {t.spot.toLocaleString('en-IN')} ({t.spot_change_pct >= 0 ? '+' : ''}{t.spot_change_pct.toFixed(2)}%)
      </p>
      <p className="font-serif text-base text-ink leading-relaxed mb-6">{data.message}</p>

      <h2 className="font-sans text-xs font-semibold uppercase tracking-widest text-text-secondary mb-3">
        Why it held
      </h2>
      <ul className="space-y-2 mb-8">
        {data.why.map((w, i) => (
          <li key={i} className="font-serif text-sm text-ink">· {w}</li>
        ))}
      </ul>

      {data.next_open_label && (
        <p className="font-sans text-xs text-text-secondary italic">
          Live read resumes {data.next_open_label}.
        </p>
      )}
    </div>
  )
}

function LiveClarity({ data }: { data: Extract<ClarityData, { mode: 'live' }> }) {
  const state = data.current.signal_state as SignalState
  const colors = STATE_COLORS[state]

  return (
    <div className="max-w-content mx-auto px-0 py-6 animate-fade-in lg:py-8">
      <div className="mb-6"><MarketTabs /></div>

      {/* State card */}
      <section className="rounded-2xl p-6 mb-6" style={{ backgroundColor: colors.bg }}>
        <p className="font-sans text-xs font-semibold uppercase tracking-widest mb-2"
           style={{ color: colors.text }}>
          {data.display_name}
        </p>
        <h1 className="font-serif text-4xl font-bold mb-3" style={{ color: colors.text }}>
          {colors.label}
        </h1>
        <div className="flex items-center gap-4 mb-2 flex-wrap">
          <StrengthBar dots={data.current.strength_dots} bucket="MODERATE" state={state} />
          <span className="font-sans text-xs text-text-secondary">
            stable for {data.current.stable_for_label}
          </span>
        </div>
        {data.current.confidence !== undefined && (
          <div className="mb-4">
            <ConfidenceBadge
              confidence={data.current.confidence}
              confidence_label={data.current.confidence_label ?? undefined}
              state={state}
            />
          </div>
        )}
        <p className="font-sans text-sm" style={{ color: colors.text }}>
          {data.current.vol_regime_label} · {data.current.spot.toLocaleString('en-IN')}
          {' '}
          <span className="opacity-70">
            ({data.current.spot_change_pct >= 0 ? '+' : ''}{data.current.spot_change_pct.toFixed(2)}%)
          </span>
        </p>
      </section>

      {/* CP5: Transition banner — shows the most recent state change with context */}
      <TransitionBanner transition={data.last_transition ?? null} />

      {/* Comfort Range */}
      <section className="mb-6">
        <h2 className="font-sans text-xs font-semibold uppercase tracking-widest text-text-secondary mb-3">
          Today's comfort range
        </h2>
        <div className="flex items-baseline justify-between">
          <span className="font-serif text-lg font-medium tabular-nums">
            {data.comfort_range.low.toLocaleString('en-IN')}
          </span>
          <span className="font-sans text-xs text-text-secondary">
            ± {data.comfort_range.width_pct}%
          </span>
          <span className="font-serif text-lg font-medium tabular-nums">
            {data.comfort_range.high.toLocaleString('en-IN')}
          </span>
        </div>
      </section>

      <div className="section-divider" />

      {/* Journey */}
      <section className="mb-6">
        <h2 className="font-sans text-xs font-semibold uppercase tracking-widest text-text-secondary mb-2">
          How today is likely to unfold
        </h2>
        <p className="font-serif text-sm text-ink leading-relaxed mb-5">{data.journey.summary}</p>
        <div className="space-y-4">
          {data.journey.path.map((step, i) => (
            <div key={i} className="pl-4 border-l-2 border-border-subtle">
              <p className="font-sans text-xs font-semibold text-text-secondary mb-1">{step.window}</p>
              <p className="font-serif text-sm text-ink leading-snug mb-1">{step.note}</p>
              <p className="font-sans text-xs text-text-secondary tabular-nums">
                Expected band: {step.expected_band.low.toLocaleString('en-IN')} – {step.expected_band.high.toLocaleString('en-IN')}
              </p>
            </div>
          ))}
        </div>
      </section>

      <div className="section-divider" />

      {/* Alternative */}
      <section className="mb-6">
        <h2 className="font-sans text-xs font-semibold uppercase tracking-widest text-text-secondary mb-2">
          If today doesn't go as expected
        </h2>
        <div className="rounded-xl border border-border-subtle p-4">
          <p className="font-sans text-xs text-text-secondary mb-1">{data.alternative.trigger}</p>
          <p className="font-serif text-base font-semibold text-ink mb-1">
            → {STATE_COLORS[data.alternative.if_then_state]?.label ?? data.alternative.if_then_state}
          </p>
          <p className="font-serif text-sm text-ink leading-relaxed">{data.alternative.note}</p>
        </div>
      </section>

      <div className="section-divider" />

      {/* Why */}
      <section className="mb-6">
        <h2 className="font-sans text-xs font-semibold uppercase tracking-widest text-text-secondary mb-3">Why</h2>
        <ul className="space-y-2">
          {data.why.map((w, i) => (
            <li key={i} className="flex gap-2 items-baseline">
              <span className="text-text-secondary text-xs">·</span>
              <p className="font-serif text-sm text-ink leading-relaxed flex-1">{w}</p>
            </li>
          ))}
        </ul>
      </section>

      {/* Best approach */}
      <section>
        <h2 className="font-sans text-xs font-semibold uppercase tracking-widest text-text-secondary mb-2">
          Best approach
        </h2>
        <p className="font-serif text-base text-ink leading-relaxed italic">{data.best_approach}</p>
      </section>
    </div>
  )
}
