import { useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { useYugStore } from '@/store'
import { yugApi } from '@/lib/api'
import { Skeleton } from '@/components/ui/Skeleton'
import { MarketTabs } from '@/components/ui/MarketTabs'
import type { DataProvenance, GlossaryEntry } from '@/lib/types'

export function Understanding() {
  const { activeMarket } = useYugStore()
  const token = useYugStore((s) => s.token)
  const [expanded, setExpanded] = useState<string | null>(null)

  const { data, isLoading, isError, error, refetch } = useQuery({
    queryKey: ['understanding', activeMarket],
    queryFn: () => yugApi.getUnderstanding(activeMarket),
    staleTime: 60 * 1000,
    enabled: !!token,    // Don't fire before login — prevents 401 noise
  })

  if (isLoading) {
    return (
      <div className="max-w-content mx-auto space-y-6 px-0 py-6 sm:px-1 lg:py-8">
        <MarketTabs />
        {[1, 2, 3, 4, 5].map(i => (
          <div key={i} className="space-y-2">
            <Skeleton className="h-5 w-40" />
            <Skeleton className="h-4 w-full" />
          </div>
        ))}
      </div>
    )
  }

  if (isError || !data) {
    return (
      <div className="max-w-content mx-auto px-0 py-12 text-center lg:py-16">
        <p className="font-serif text-base text-ink mb-2">Loading market understanding…</p>
        <p className="font-sans text-xs text-text-secondary mb-6">
          {(error as Error | undefined)?.message ?? 'Will retry shortly.'}
        </p>
        <button onClick={() => refetch()} className="btn-primary">Retry</button>
      </div>
    )
  }

  // Honest mode: backend returns a feed_unavailable envelope when there is
  // no real spot price.  Render a calm message — never fabricated Greeks.
  if ((data as { mode?: string }).mode === 'feed_unavailable') {
    const env = data as unknown as { message: string }
    return (
      <div className="max-w-content mx-auto px-0 py-6 lg:py-8">
        <MarketTabs />
        <div className="mt-12 rounded-2xl border border-border-subtle p-8 text-center bg-paper-soft">
          <p className="font-serif text-lg text-ink mb-3">Feed unavailable</p>
          <p className="font-sans text-sm text-text-secondary leading-relaxed max-w-md mx-auto">
            {env.message}
          </p>
        </div>
      </div>
    )
  }

  const isWeekendMode = data.session_state === 'WEEKEND' || data.session_state === 'HOLIDAY'

  return (
    <div className="max-w-content mx-auto px-0 py-6 animate-fade-in lg:py-8">
      <div className="mb-6">
        <MarketTabs />
      </div>

      {/* Headline + provenance */}
      <header className="mb-8">
        <h1 className="font-serif text-2xl font-bold text-ink mb-2 leading-snug">
          {data.headline}
        </h1>
        <div className="flex items-baseline justify-between">
          <p className="font-sans text-xs text-text-secondary">
            Read time · about {data.read_time_seconds}s
          </p>
          {data.provenance_label && (
            <ProvenanceBadge provenance={data.provenance} label={data.provenance_label} />
          )}
        </div>
      </header>

      {/* Daily-locked insight — same content for every user, all day */}
      {data.daily_insight && (
        <section className="mb-10 rounded-2xl border border-border-subtle p-6 bg-paper-soft">
          <div className="flex items-baseline justify-between mb-3">
            <p className="font-sans text-xs font-semibold uppercase tracking-widest text-text-secondary">
              Today's read
            </p>
            <span className="font-sans text-[10px] uppercase tracking-wider text-text-secondary/70">
              {data.daily_insight.source === 'gemini_locked' ? 'AI · locked for the day' : 'locked for the day'}
            </span>
          </div>
          <h2 className="font-serif text-lg font-semibold text-ink mb-4 leading-snug">
            {data.daily_insight.headline}
          </h2>

          {data.daily_insight.what_today.length > 0 && (
            <div className="mb-4">
              <h3 className="font-sans text-xs font-semibold text-text-secondary mb-2">What today felt like</h3>
              <ul className="space-y-1.5">
                {data.daily_insight.what_today.map((b, i) => (
                  <li key={i} className="font-serif text-sm text-ink leading-relaxed">· {b}</li>
                ))}
              </ul>
            </div>
          )}

          {data.daily_insight.what_to_watch.length > 0 && (
            <div className="mb-4">
              <h3 className="font-sans text-xs font-semibold text-text-secondary mb-2">What to watch next</h3>
              <ul className="space-y-1.5">
                {data.daily_insight.what_to_watch.map((b, i) => (
                  <li key={i} className="font-serif text-sm text-ink leading-relaxed">· {b}</li>
                ))}
              </ul>
            </div>
          )}

          {data.daily_insight.concept && (
            <div className="mt-4 pt-4 border-t border-border-subtle/60">
              <h3 className="font-serif text-base font-semibold text-ink mb-1">
                {data.daily_insight.concept.title}
              </h3>
              <p className="font-serif text-sm text-ink leading-relaxed">
                {data.daily_insight.concept.body}
              </p>
            </div>
          )}
        </section>
      )}

      {/* Concept of the Week (weekend mode) */}
      {isWeekendMode && data.concept_of_week && (
        <section className="mb-10 rounded-2xl border border-border-subtle p-6 bg-paper-soft">
          <p className="font-sans text-xs font-semibold uppercase tracking-widest text-text-secondary mb-2">
            Concept of the week
          </p>
          <h2 className="font-serif text-xl font-semibold text-ink mb-2">
            {data.concept_of_week.title}
          </h2>
          <p className="font-serif text-sm text-ink leading-relaxed mb-4">
            {data.concept_of_week.summary}
          </p>
          <ul className="space-y-2 mb-4">
            {data.concept_of_week.explanation.map((line, i) => (
              <li key={i} className="font-serif text-sm text-ink leading-relaxed">
                · {line}
              </li>
            ))}
          </ul>
          <p className="font-serif text-sm text-ink italic">
            {data.concept_of_week.takeaway}
          </p>
        </section>
      )}

      {/* Behaviours */}
      <section className="mb-10">
        <h2 className="font-sans text-xs font-semibold uppercase tracking-widest text-text-secondary mb-4">
          What's going on
        </h2>
        <div className="space-y-5">
          {data.behaviours.map((b, i) => (
            <div key={i}>
              <h3 className="font-sans text-sm font-semibold text-ink mb-1">
                {b.title}
              </h3>
              <p className="font-serif text-sm text-ink leading-relaxed mb-1">
                {b.plain}
              </p>
              <p className="font-sans text-xs text-text-secondary leading-relaxed">
                {b.why_it_matters}
              </p>
            </div>
          ))}
        </div>
      </section>

      <div className="section-divider" />

      {/* Glossary */}
      <section>
        <h2 className="font-sans text-xs font-semibold uppercase tracking-widest text-text-secondary mb-4">
          Every term, in one line
        </h2>

        <div className="space-y-0">
          {data.glossary.map((g, idx) => {
            const isOpen = expanded === g.term
            return (
              <div key={g.term}>
                <button
                  className="w-full text-left py-4"
                  onClick={() => setExpanded(prev => prev === g.term ? null : g.term)}
                >
                  <div className="flex items-baseline justify-between gap-3 mb-1 flex-wrap">
                    <h3 className="font-sans text-sm font-semibold text-ink">{g.term}</h3>
                    <div className="flex items-baseline gap-2">
                      <span className="font-sans text-xs text-text-secondary tabular-nums text-right">
                        {g.today_value}
                      </span>
                      {g.provenance && g.provenance !== 'live' && (
                        <InlineProvenanceBadge entry={g} />
                      )}
                    </div>
                  </div>
                  <p className="font-serif text-sm text-ink leading-snug">
                    {g.plain}
                  </p>
                  {isOpen && (
                    <p className="font-sans text-xs text-text-secondary mt-2 leading-relaxed animate-slide-up">
                      <span className="font-semibold">Today: </span>
                      {g.today_means}
                    </p>
                  )}
                </button>
                {idx < data.glossary.length - 1 && (
                  <div className="border-t border-border-subtle" />
                )}
              </div>
            )
          })}
        </div>
      </section>

      {data.last_updated_ts && (
        <p className="font-sans text-xs text-text-secondary text-center mt-8 italic">
          Last updated {formatTimestamp(data.last_updated_ts)}
        </p>
      )}
    </div>
  )
}

// ─────────────────────────────────────────────────────────────────────────────
// Provenance badges
// ─────────────────────────────────────────────────────────────────────────────

function ProvenanceBadge({ provenance, label }: {
  provenance?: DataProvenance
  label: string
}) {
  const color = badgeColor(provenance)
  return (
    <span
      className="inline-flex items-center px-2 py-0.5 rounded-full font-sans text-[10px] uppercase tracking-wider"
      style={{ backgroundColor: color.bg, color: color.text }}
    >
      {label}
    </span>
  )
}

function InlineProvenanceBadge({ entry }: { entry: GlossaryEntry }) {
  if (!entry.provenance || entry.provenance === 'live') return null
  const short = shortLabel(entry.provenance)
  if (!short) return null
  return (
    <span
      className="font-sans text-[9px] uppercase tracking-wider opacity-70 italic"
      title={entry.provenance_label}
    >
      {short}
    </span>
  )
}

function badgeColor(p?: DataProvenance) {
  switch (p) {
    case 'live':              return { bg: '#EEF5FA', text: '#0A1931' }
    case 'as_of_close':       return { bg: '#ECF4FA', text: '#4A7FA7' }
    case 'last_seen_friday':  return { bg: '#F6FAFD', text: '#1A3D63' }
    case 'synthesized':       return { bg: '#E4EFF7', text: '#1A3D63' }
    case 'unavailable':       return { bg: '#F6FAFD', text: '#1A3D63' }
    default:                  return { bg: '#F6FAFD', text: '#1A3D63' }
  }
}

function shortLabel(p: DataProvenance): string | null {
  switch (p) {
    case 'as_of_close':      return 'at close'
    case 'last_seen_friday': return 'Fri close'
    case 'synthesized':      return 'demo'
    case 'unavailable':      return 'n/a'
    default:                 return null
  }
}

function formatTimestamp(ts: number): string {
  const d = new Date(ts * 1000)
  return d.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })
}
