import { useState } from 'react'
import { useQuery, useMutation } from '@tanstack/react-query'
import { useYugStore } from '@/store'
import { yugApi } from '@/lib/api'
import { STATE_COLORS, type SignalState, type OptionChoice, type PlanPreview } from '@/lib/types'
import { MarketTabs } from '@/components/ui/MarketTabs'
import { Skeleton } from '@/components/ui/Skeleton'
import { ModeShell, useMarketSession } from '@/market_session'

const RISK_LABELS = ['', 'Very low', 'Low', 'Moderate', 'High', 'Very high']

function ScaleBar({ value, max = 5, color = '#1A3D63' }: { value: number; max?: number; color?: string }) {
  return (
    <div className="flex gap-1">
      {Array.from({ length: max }).map((_, i) => (
        <div
          key={i}
          className="h-1.5 w-6 rounded-sm"
          style={{ backgroundColor: i < value ? color : '#D9E8F3' }}
        />
      ))}
    </div>
  )
}

export function TradePlanner() {
  const { activeMarket } = useYugStore()
  const { clock } = useMarketSession()
  const [selectedChoice, setSelectedChoice] = useState<OptionChoice | null>(null)
  const [preview, setPreview] = useState<PlanPreview | null>(null)

  const { data, isLoading, isError, error, refetch } = useQuery({
    queryKey: ['plan', activeMarket],
    queryFn: () => yugApi.getPlan(activeMarket),
    staleTime: 60 * 1000,
  })

  const previewMut = useMutation({
    mutationFn: ({ choice }: { choice: OptionChoice }) =>
      yugApi.previewPlan(activeMarket, choice),
    onSuccess: (data) => setPreview(data),
  })

  function handleChoose(choice: OptionChoice) {
    setSelectedChoice(choice)
    previewMut.mutate({ choice })
  }

  // ── Session-aware: if the backend says planner is offline, render shell ─
  if (data && data.mode !== 'active') {
    return (
      <div className="max-w-content mx-auto px-0 pt-4 lg:pt-8">
        <MarketTabs />
        {clock && <ModeShell screen="planner" clock={clock} />}
      </div>
    )
  }

  if (isLoading) {
    return (
      <div className="max-w-content mx-auto space-y-6 px-0 py-6 sm:px-1 lg:py-8">
        <MarketTabs />
        <Skeleton className="h-12 w-full" />
        <Skeleton className="h-32 w-full" />
        <Skeleton className="h-32 w-full" />
      </div>
    )
  }

  if (isError || !data) {
    return (
      <div className="max-w-content mx-auto px-0 py-12 text-center lg:py-16">
        <p className="font-serif text-base text-ink mb-2">The planner is loading.</p>
        <p className="font-sans text-xs text-text-secondary mb-6">
          {(error as Error | undefined)?.message ?? 'Will retry shortly.'}
        </p>
        <button onClick={() => refetch()} className="btn-primary">Retry</button>
      </div>
    )
  }

  const stateColors = STATE_COLORS[data.today_state as SignalState]

  return (
    <div className="max-w-content mx-auto px-0 py-6 animate-fade-in lg:py-8">
      <div className="mb-6">
        <MarketTabs />
      </div>

      {/* Header: today's state + headline */}
      <header className="mb-8">
        <p className="font-sans text-xs font-semibold uppercase tracking-widest mb-2"
           style={{ color: stateColors.text }}>
          {data.today_label}
        </p>
        <h1 className="font-serif text-2xl font-bold text-ink mb-2">
          {data.headline}
        </h1>
        <p className="font-sans text-xs text-text-secondary">
          Comfort range: {data.comfort_range.low.toLocaleString('en-IN')} – {data.comfort_range.high.toLocaleString('en-IN')}
          {' · '}Volatility: {data.vol_regime}
        </p>
      </header>

      {/* All 4 choices in a single window */}
      <section className="space-y-4 mb-8">
        {data.choices.map((c) => {
          const isSelected = selectedChoice === c.choice
          return (
            <button
              key={c.choice}
              onClick={() => handleChoose(c.choice)}
              className={`w-full text-left rounded-xl border p-5 transition-all ${
                isSelected
                  ? 'border-accent shadow-sm bg-paper'
                  : 'border-border-subtle hover:border-accent'
              }`}
            >
              <div className="flex items-baseline justify-between mb-3">
                <h3 className="font-serif text-base font-semibold text-ink">{c.label}</h3>
                <span className="font-sans text-xs font-semibold uppercase tracking-wide text-text-secondary">
                  {c.fit_label}
                </span>
              </div>

              <div className="grid grid-cols-2 gap-4 mb-3">
                <div>
                  <p className="font-sans text-xs text-text-secondary mb-1">Fit today</p>
                  <ScaleBar value={c.fit_score} color="#0A1931" />
                </div>
                <div>
                  <p className="font-sans text-xs text-text-secondary mb-1">Risk · {c.risk_label}</p>
                  <ScaleBar value={c.risk_scale} color="#4A7FA7" />
                </div>
              </div>

              <p className="font-serif text-sm text-ink leading-relaxed mb-2">
                {c.how_it_fits_today}
              </p>

              {isSelected && (
                <div className="mt-3 pt-3 border-t border-border-subtle space-y-2 animate-slide-up">
                  <p className="font-sans text-xs font-semibold text-text-secondary uppercase tracking-wide">
                    Where to be careful
                  </p>
                  {c.where_to_be_careful.map((w, i) => (
                    <p key={i} className="font-sans text-xs text-text-secondary leading-relaxed">
                      · {w}
                    </p>
                  ))}
                </div>
              )}
            </button>
          )
        })}
      </section>

      {/* Yug's opinion on the selected choice */}
      {preview && (
        <section className="rounded-2xl bg-ink/[.03] p-5 mb-8 animate-slide-up">
          <h3 className="font-sans text-xs font-semibold uppercase tracking-widest text-text-secondary mb-2">
            Yug's opinion
          </h3>
          <p className="font-serif text-base text-ink leading-relaxed mb-3">
            {preview.opinion}
          </p>
          {preview.sizing_note && (
            <p className="font-sans text-xs text-text-secondary italic">
              {preview.sizing_note}
            </p>
          )}
        </section>
      )}

      {/* Self-check footer */}
      <section className="rounded-xl border border-border-subtle p-4">
        <p className="font-sans text-xs text-text-secondary leading-relaxed italic">
          {data.self_check}
        </p>
      </section>
    </div>
  )
}
