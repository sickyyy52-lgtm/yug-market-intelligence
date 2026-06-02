import { type ReactNode } from 'react'
import { useQuery } from '@tanstack/react-query'
import { Link, useLocation } from 'react-router-dom'
import { Skeleton } from '@/components/ui/Skeleton'
import { yugApi } from '@/lib/api'
import type {
  BriefData,
  BriefNewsExtras,
  BriefWeekdayData,
  BriefWeekendData,
  Market,
  MarketClockInfo,
  NewsHeadline,
  UnderstandingData,
  UserProfileData,
} from '@/lib/types'
import { useMarketSession } from '@/market_session'
import { useYugStore } from '@/store'

export function DailyBrief() {
  const location = useLocation()
  const token = useYugStore((state) => state.token)
  const authReady = useYugStore((state) => state.authReady)
  const currentUser = useYugStore((state) => state.currentUser)
  const profileRevision = useYugStore((state) => state.profileRevision)
  const isDashboardRoute = location.pathname === '/dashboard'

  const { data, isLoading, isError, error, refetch } = useQuery({
    queryKey: ['brief', token ?? 'no-token', currentUser?.email ?? 'no-email', profileRevision],
    queryFn: yugApi.getBrief,
    staleTime: 5 * 60 * 1000,
    retry: 1,
    enabled: !!token && authReady,
  })

  if (!authReady) {
    return (
      <div className="mx-auto max-w-6xl space-y-4 px-0 py-6 lg:space-y-5 lg:px-1 lg:py-8">
        <Skeleton className="h-48 w-full rounded-[32px]" />
        <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
          {Array.from({ length: 4 }).map((_, index) => (
            <Skeleton key={index} className="h-32 rounded-[24px]" />
          ))}
        </div>
      </div>
    )
  }

  if (isLoading) {
    return (
      <div className="mx-auto max-w-6xl space-y-4 px-0 py-6 lg:space-y-5 lg:px-1 lg:py-8">
        <Skeleton className="h-48 w-full rounded-[32px]" />
        <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
          {Array.from({ length: 4 }).map((_, index) => (
            <Skeleton key={index} className="h-32 rounded-[24px]" />
          ))}
        </div>
        <div className="grid gap-4 lg:grid-cols-12">
          <Skeleton className="h-80 rounded-[28px] lg:col-span-8" />
          <Skeleton className="h-80 rounded-[28px] lg:col-span-4" />
        </div>
      </div>
    )
  }

  if (isError || !data) {
    return (
      <div className="max-w-content mx-auto px-6 py-16 text-center">
        <p className="mb-2 font-serif text-base text-ink">The brief is still calibrating.</p>
        <p className="mb-6 font-sans text-xs text-text-secondary">
          {(error as Error | undefined)?.message ?? 'Try again in a moment.'}
        </p>
        <button onClick={() => refetch()} className="btn-primary">Retry</button>
      </div>
    )
  }

  if (data.mode === 'weekend') {
    if (isDashboardRoute) {
      return <DashboardWeekend data={data as BriefWeekendData & BriefNewsExtras} />
    }
    return <WeekendBrief data={data as BriefWeekendData & BriefNewsExtras} />
  }

  if (isDashboardRoute) {
    return <DashboardWeekday data={data as BriefWeekdayData & BriefNewsExtras} />
  }

  return <WeekdayBrief data={data as BriefWeekdayData & BriefNewsExtras} />
}

type DashboardMeta = {
  activeMarket: Market
  clock?: MarketClockInfo | null
  currentUser?: UserProfileData | null
  understanding?: UnderstandingData
}

function useDashboardMeta(): DashboardMeta {
  const token = useYugStore((state) => state.token)
  const activeMarket = useYugStore((state) => state.activeMarket)
  const currentUser = useYugStore((state) => state.currentUser)
  const { clock } = useMarketSession()

  const { data: understanding } = useQuery({
    queryKey: ['understanding', activeMarket],
    queryFn: () => yugApi.getUnderstanding(activeMarket),
    enabled: !!token,
    staleTime: 60 * 1000,
    retry: 1,
  })

  return { activeMarket, clock, currentUser, understanding }
}

function DashboardWeekend({ data }: { data: BriefWeekendData & BriefNewsExtras }) {
  const meta = useDashboardMeta()
  const weekStory = data.week?.story?.[0]
  const message = data.message ?? weekStory ?? 'YUG is preparing the next trading session.'

  return (
    <DashboardShell brief={data} meta={meta}>
      <section className="col-span-12 space-y-4 lg:col-span-8">
        <article className="rounded-[28px] border border-panel-border bg-white p-6">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div>
              <p className="text-[11px] font-semibold uppercase tracking-[0.22em] text-text-secondary">
                Weekly Market Note
              </p>
              <h2 className="mt-2 text-2xl font-semibold tracking-tight text-ink">
                {data.session_label}
              </h2>
            </div>
            <span className="rounded-full border border-panel-border px-3 py-1 text-xs font-medium text-text-secondary">
              {data.date_label}
            </span>
          </div>

          <p className="mt-5 max-w-4xl text-base leading-7 text-ink">{message}</p>

          <div className="mt-6 grid gap-3 sm:grid-cols-2">
            <MetricBlock label="Next Open" value={data.next_open_label ?? 'Scheduled soon'} tone="dark" />
            <MetricBlock label="Last Sync" value={formatSyncTime(data.captured_at_ts)} tone="light" />
          </div>
        </article>

        {data.week?.table?.length ? (
          <article className="rounded-[28px] border border-panel-border bg-white p-6">
            <div className="flex flex-wrap items-center justify-between gap-3">
              <div>
                <p className="text-[11px] font-semibold uppercase tracking-[0.22em] text-text-secondary">
                  Week In Numbers
                </p>
                <h3 className="mt-2 text-xl font-semibold text-ink">
                  Index performance snapshot
                </h3>
              </div>
              <p className="text-sm text-text-secondary">
                {data.week.week_start} to {data.week.week_end}
              </p>
            </div>

            <div className="mt-5 grid gap-3 md:grid-cols-3">
              {data.week.table.map((row) => (
                <div
                  key={row.market}
                  className="rounded-2xl border border-panel-border bg-canvas px-4 py-4"
                >
                  <div className="flex items-start justify-between gap-3">
                    <div>
                      <p className="text-sm font-semibold text-ink">{row.market}</p>
                      <p className="mt-1 text-xs text-text-secondary">
                        Mon {row.open_monday.toLocaleString('en-IN')} to Fri {row.close_friday.toLocaleString('en-IN')}
                      </p>
                    </div>
                    <p className="text-lg font-semibold text-ink">
                      {row.change_pct >= 0 ? '+' : ''}
                      {row.change_pct.toFixed(2)}%
                    </p>
                  </div>

                  <dl className="mt-4 grid grid-cols-2 gap-3 text-sm">
                    <div>
                      <dt className="text-text-secondary">High</dt>
                      <dd className="mt-1 font-medium text-ink">{row.high_week.toLocaleString('en-IN')}</dd>
                    </div>
                    <div>
                      <dt className="text-text-secondary">Low</dt>
                      <dd className="mt-1 font-medium text-ink">{row.low_week.toLocaleString('en-IN')}</dd>
                    </div>
                  </dl>
                </div>
              ))}
            </div>
          </article>
        ) : null}
      </section>

      <aside className="col-span-12 space-y-4 lg:col-span-4">
        <article className="rounded-[28px] border border-panel-border bg-white p-6">
          <p className="text-[11px] font-semibold uppercase tracking-[0.22em] text-text-secondary">
            Weekend Context
          </p>
          <div className="mt-4 space-y-3">
            {data.week?.moments?.length ? (
              data.week.moments.slice(0, 4).map((moment, index) => (
                <div
                  key={`${moment.time}-${index}`}
                  className="rounded-2xl border border-panel-border bg-canvas px-4 py-3"
                >
                  <p className="text-xs font-semibold uppercase tracking-[0.18em] text-text-secondary">
                    {moment.time}
                  </p>
                  <p className="mt-2 text-sm leading-6 text-ink">{moment.note}</p>
                </div>
              ))
            ) : (
              <p className="rounded-2xl border border-dashed border-panel-border px-4 py-5 text-sm text-text-secondary">
                Weekend recap is building. Fresh context will appear here as the next session approaches.
              </p>
            )}
          </div>
        </article>

        <DashboardHeadlinesPanel
          headlines={data.news_headlines}
          dateIso={data.news_date_iso}
          emptyLabel="Headlines will surface here once the next cycle is synced."
        />
      </aside>
    </DashboardShell>
  )
}

function DashboardWeekday({ data }: { data: BriefWeekdayData & BriefNewsExtras }) {
  const meta = useDashboardMeta()
  const outcome = data.yesterday?.yug_read_vs_reality

  return (
    <DashboardShell brief={data} meta={meta}>
      <section className="col-span-12 space-y-4 lg:col-span-8">
        <article className="rounded-[28px] border border-panel-border bg-white p-6">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div>
              <p className="text-[11px] font-semibold uppercase tracking-[0.22em] text-text-secondary">
                Today&apos;s Setup
              </p>
              <h2 className="mt-2 text-2xl font-semibold tracking-tight text-ink">
                {data.today_setup.headline}
              </h2>
            </div>
            <span className="rounded-full border border-panel-border px-3 py-1 text-xs font-medium text-text-secondary">
              {data.today_setup.first_read_label}
            </span>
          </div>

          <p className="mt-5 max-w-4xl text-base leading-7 text-ink">
            {data.today_setup.summary}
          </p>

          <div className="mt-6 grid gap-3 md:grid-cols-2 xl:grid-cols-4">
            {data.today_setup.calendar.map((event, index) => (
              <div
                key={`${event.time}-${event.event}-${index}`}
                className="rounded-2xl border border-panel-border bg-canvas px-4 py-4"
              >
                <p className="text-xs font-semibold uppercase tracking-[0.18em] text-text-secondary">
                  {event.time}
                </p>
                <p className="mt-2 text-sm font-medium leading-6 text-ink">{event.event}</p>
                <p className="mt-2 text-xs text-text-secondary">{event.impact}</p>
              </div>
            ))}
          </div>
        </article>

        <div className="grid gap-4 lg:grid-cols-12">
          <article className="rounded-[28px] border border-panel-border bg-white p-6 lg:col-span-7">
            <p className="text-[11px] font-semibold uppercase tracking-[0.22em] text-text-secondary">
              Previous Session
            </p>
            <div className="mt-4 space-y-4">
              {data.yesterday?.closes?.length ? (
                data.yesterday.closes.map((close) => (
                  <div
                    key={close.market}
                    className="flex items-center justify-between gap-3 rounded-2xl border border-panel-border bg-canvas px-4 py-3"
                  >
                    <div>
                      <p className="text-sm font-semibold text-ink">{close.market}</p>
                      <p className="mt-1 text-xs text-text-secondary">Closing print</p>
                    </div>
                    <div className="text-right">
                      <p className="text-sm font-semibold text-ink">
                        {close.close.toLocaleString('en-IN', { maximumFractionDigits: 2 })}
                      </p>
                      <p className="mt-1 text-xs text-text-secondary">
                        {close.change_pct >= 0 ? '+' : ''}
                        {close.change_pct.toFixed(2)}%
                      </p>
                    </div>
                  </div>
                ))
              ) : (
                <p className="rounded-2xl border border-dashed border-panel-border px-4 py-5 text-sm text-text-secondary">
                  Previous session context will appear here after the next captured market close.
                </p>
              )}

              {outcome ? (
                <div className="rounded-2xl border border-panel-border px-4 py-4">
                  <p className="text-sm leading-7 text-ink">
                    Yug called <span className="font-semibold">{outcome.yug_read}</span> - {outcome.summary}
                  </p>
                </div>
              ) : null}
            </div>
          </article>

          <article className="rounded-[28px] border border-panel-border bg-white p-6 lg:col-span-5">
            <p className="text-[11px] font-semibold uppercase tracking-[0.22em] text-text-secondary">
              Overnight Context
            </p>
            <div className="mt-4 space-y-3">
              {data.while_you_slept.map((item, index) => (
                <div
                  key={`${item.label}-${index}`}
                  className="rounded-2xl border border-panel-border bg-canvas px-4 py-3"
                >
                  <div className="flex items-start justify-between gap-3">
                    <p className="text-sm font-medium text-ink">{item.label}</p>
                    <p className="text-sm text-ink">{item.value}</p>
                  </div>
                  {item.note ? (
                    <p className="mt-2 text-xs leading-5 text-text-secondary">{item.note}</p>
                  ) : null}
                </div>
              ))}
            </div>
          </article>
        </div>
      </section>

      <aside className="col-span-12 space-y-4 lg:col-span-4">
        <DashboardHeadlinesPanel
          headlines={data.news_headlines}
          dateIso={data.news_date_iso}
          emptyLabel="No synced headlines yet for this cycle."
        />

        {data.data_freshness === 'first_day' && data.first_run_message ? (
          <article className="rounded-[28px] border border-panel-border bg-white p-6">
            <p className="text-[11px] font-semibold uppercase tracking-[0.22em] text-text-secondary">
              Calibration
            </p>
            <p className="mt-4 text-sm leading-7 text-ink">{data.first_run_message}</p>
          </article>
        ) : null}
      </aside>
    </DashboardShell>
  )
}

function DashboardShell({
  brief,
  meta,
  children,
}: {
  brief: BriefData & BriefNewsExtras
  meta: DashboardMeta
  children: ReactNode
}) {
  return (
    <div className="grid grid-cols-12 gap-3 px-0 py-1 lg:gap-4 lg:px-1 lg:py-2">
      <DashboardHero brief={brief} meta={meta} />
      <DashboardOverviewCards brief={brief} meta={meta} />
      <DashboardQuickActions />
      {children}
    </div>
  )
}

function DashboardHero({
  brief,
  meta,
}: {
  brief: BriefData & BriefNewsExtras
  meta: DashboardMeta
}) {
  const heroGreeting = brief.greeting.includes(',')
    ? brief.greeting.split(',')[0]?.trim() || brief.greeting
    : brief.greeting
  const heroName = meta.currentUser?.full_name?.trim()
    || brief.greeting.split(',').slice(1).join(',').trim()
    || 'YUG User'

  const stats = [
    {
      label: 'Market Status',
      value: meta.clock?.state_label ?? brief.session_label,
      detail: meta.clock?.is_live_facing ? 'Live terminal state' : 'Closed-session state',
    },
    {
      label: 'Next Open',
      value: meta.clock?.next_open_label ?? (brief.mode === 'weekend' ? brief.next_open_label ?? 'Scheduled soon' : 'Watching session clock'),
      detail: meta.clock?.next_event_label ?? brief.date_label,
    },
    {
      label: 'Last Sync',
      value: formatSyncTime(brief.captured_at_ts),
      detail: brief.news_date_iso ? formatNewsDate(brief.news_date_iso) : 'Dashboard feed',
    },
    {
      label: 'Coverage',
      value: marketLabel(meta.activeMarket),
      detail: `${brief.news_headlines?.length ?? 0} linked headlines`,
    },
  ]

  return (
    <section className="col-span-12 overflow-hidden rounded-[28px] bg-[#0A1931] px-5 py-5 text-white sm:px-6 sm:py-6 lg:rounded-[32px] lg:px-10">
      <div className="grid gap-6 lg:grid-cols-[minmax(0,1.45fr)_minmax(320px,0.9fr)]">
        <div className="space-y-4">
          <div className="inline-flex items-center rounded-full border border-white/15 bg-white/5 px-3 py-1 text-[11px] font-semibold uppercase tracking-[0.26em] text-white/70">
            Market Intelligence Terminal
          </div>

          <div className="space-y-2">
            <p className="text-sm font-medium uppercase tracking-[0.18em] text-[#B3CFE5]">
              {heroGreeting}
            </p>
            <h1 className="text-3xl font-semibold tracking-tight sm:text-4xl lg:text-5xl">{heroName}</h1>
            <p className="max-w-2xl text-sm leading-7 text-[#B3CFE5] sm:text-base">
              {brief.date_label} - {brief.session_label}. Your dashboard is aligned for a fast read on market context, session timing, and next actions.
            </p>
          </div>
        </div>

        <div className="grid gap-3 sm:grid-cols-2">
          {stats.map((stat) => (
            <div
              key={stat.label}
              className="rounded-2xl border border-white/10 bg-white/5 px-4 py-4"
            >
              <p className="text-[11px] font-semibold uppercase tracking-[0.2em] text-white/60">
                {stat.label}
              </p>
              <p className="mt-3 text-lg font-semibold leading-tight text-white">{stat.value}</p>
              <p className="mt-2 text-xs leading-5 text-[#B3CFE5]">{stat.detail}</p>
            </div>
          ))}
        </div>
      </div>
    </section>
  )
}

function DashboardOverviewCards({
  brief,
  meta,
}: {
  brief: BriefData & BriefNewsExtras
  meta: DashboardMeta
}) {
  const cards = [
    {
      label: 'Market Status',
      value: meta.clock?.state_label ?? 'Loading',
      detail: meta.clock?.next_open_label ?? (meta.clock?.is_live_facing ? 'Live now' : 'Awaiting next session'),
    },
    {
      label: 'Headlines Count',
      value: String(brief.news_headlines?.length ?? 0),
      detail: brief.news_date_iso ? formatNewsDate(brief.news_date_iso) : brief.session_label,
    },
    {
      label: 'Learn Status',
      value: getLearnStatus(meta.understanding),
      detail: meta.understanding ? getLearnDetail(meta.understanding) : marketLabel(meta.activeMarket),
    },
    {
      label: 'Last Login',
      value: meta.currentUser ? formatLastLogin(meta.currentUser.last_login) : 'Loading',
      detail: meta.currentUser?.email ?? 'Account',
    },
  ]

  return (
    <section className="col-span-12 grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
      {cards.map((card) => (
        <article
          key={card.label}
          className="rounded-[24px] border border-panel-border bg-white px-4 py-4 transition-transform duration-200 lg:px-5 lg:py-5 lg:hover:-translate-y-0.5"
        >
          <p className="text-[11px] font-semibold uppercase tracking-[0.22em] text-text-secondary">
            {card.label}
          </p>
          <p className="mt-4 text-[24px] font-semibold leading-none tracking-tight text-ink lg:text-[28px]">
            {card.value}
          </p>
          <p className="mt-3 text-sm leading-6 text-text-secondary">{card.detail}</p>
        </article>
      ))}
    </section>
  )
}

function DashboardQuickActions() {
  const actions = [
    {
      title: 'Open Brief',
      description: 'Daily market summary and headlines',
      href: '/brief',
      icon: <BriefIcon />,
    },
    {
      title: 'View Clarity',
      description: 'Signal and context for the active market',
      href: '/clarity',
      icon: <ClarityIcon />,
    },
    {
      title: 'Open Planner',
      description: 'Structure the next trade with constraints',
      href: '/plan',
      icon: <PlanIcon />,
    },
    {
      title: 'Open Learn',
      description: 'Plain-English market understanding',
      href: '/understanding',
      icon: <LearnIcon />,
    },
  ]

  return (
    <section className="col-span-12 rounded-[24px] border border-panel-border bg-white p-4 lg:rounded-[28px] lg:p-5">
      <div className="flex items-center justify-between gap-3">
        <div>
          <p className="text-[11px] font-semibold uppercase tracking-[0.22em] text-text-secondary">
            Quick Actions
          </p>
          <h2 className="mt-2 text-xl font-semibold text-ink">Jump straight into the terminal views</h2>
        </div>
      </div>

      <div className="mt-5 grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
        {actions.map((action) => (
          <Link
            key={action.href}
            to={action.href}
            className="group rounded-[20px] border border-panel-border bg-canvas px-4 py-4 transition-transform duration-200 hover:border-[#4A7FA7] lg:rounded-[24px] lg:px-5 lg:py-5 lg:hover:-translate-y-0.5"
          >
            <div className="flex h-11 w-11 items-center justify-center rounded-2xl bg-[#0A1931] text-white">
              {action.icon}
            </div>
            <p className="mt-4 text-base font-semibold text-ink">{action.title}</p>
            <p className="mt-2 text-sm leading-6 text-text-secondary">{action.description}</p>
            <p className="mt-4 text-xs font-semibold uppercase tracking-[0.18em] text-[#4A7FA7]">
              Open view
            </p>
          </Link>
        ))}
      </div>
    </section>
  )
}

function DashboardHeadlinesPanel({
  headlines,
  dateIso,
  emptyLabel,
}: {
  headlines: NewsHeadline[] | undefined
  dateIso: string | undefined
  emptyLabel: string
}) {
  return (
    <article className="rounded-[28px] border border-panel-border bg-white p-6">
      <div className="flex items-center justify-between gap-3">
        <div>
          <p className="text-[11px] font-semibold uppercase tracking-[0.22em] text-text-secondary">
            Market Headlines
          </p>
          <h3 className="mt-2 text-xl font-semibold text-ink">Latest linked context</h3>
        </div>
        <span className="text-xs text-text-secondary">
          {dateIso ? formatNewsDate(dateIso) : 'Waiting for sync'}
        </span>
      </div>

      {!headlines?.length ? (
        <p className="mt-5 rounded-2xl border border-dashed border-panel-border px-4 py-5 text-sm text-text-secondary">
          {emptyLabel}
        </p>
      ) : (
        <div className="mt-5 space-y-3">
          {headlines.slice(0, 4).map((headline) => (
            <a
              key={headline.url}
              href={headline.url}
              target="_blank"
              rel="noopener noreferrer"
              className="block rounded-2xl border border-panel-border bg-canvas px-4 py-4 transition-colors duration-200 hover:border-[#4A7FA7]"
            >
              <p className="text-sm font-medium leading-6 text-ink">{headline.title}</p>
              <div className="mt-3 flex items-center gap-2 text-xs text-text-secondary">
                <span className="font-semibold uppercase tracking-[0.16em]">{headline.source}</span>
                <span>{formatRelativeTime(headline.published_iso)}</span>
              </div>
            </a>
          ))}
        </div>
      )}
    </article>
  )
}

function MetricBlock({
  label,
  value,
  tone,
}: {
  label: string
  value: string
  tone: 'dark' | 'light'
}) {
  return (
    <div
      className={
        tone === 'dark'
          ? 'rounded-2xl bg-[#0A1931] px-4 py-4 text-white'
          : 'rounded-2xl border border-panel-border bg-canvas px-4 py-4'
      }
    >
      <p
        className={
          tone === 'dark'
            ? 'text-[11px] font-semibold uppercase tracking-[0.2em] text-white/65'
            : 'text-[11px] font-semibold uppercase tracking-[0.2em] text-text-secondary'
        }
      >
        {label}
      </p>
      <p className={tone === 'dark' ? 'mt-3 text-lg font-semibold text-white' : 'mt-3 text-lg font-semibold text-ink'}>
        {value}
      </p>
    </div>
  )
}

function BriefIcon() {
  return (
    <svg viewBox="0 0 24 24" className="h-5 w-5" fill="none" stroke="currentColor" strokeWidth="1.8">
      <path d="M7 5.5h10a1.5 1.5 0 0 1 1.5 1.5v10A1.5 1.5 0 0 1 17 18.5H7A1.5 1.5 0 0 1 5.5 17V7A1.5 1.5 0 0 1 7 5.5Z" />
      <path d="M8.5 9h7M8.5 12h7M8.5 15h4.5" />
    </svg>
  )
}

function ClarityIcon() {
  return (
    <svg viewBox="0 0 24 24" className="h-5 w-5" fill="none" stroke="currentColor" strokeWidth="1.8">
      <path d="M5.5 16.5 10 12l3 2.5 5.5-6" />
      <path d="M6 6.5h12A1.5 1.5 0 0 1 19.5 8v8A1.5 1.5 0 0 1 18 17.5H6A1.5 1.5 0 0 1 4.5 16V8A1.5 1.5 0 0 1 6 6.5Z" />
    </svg>
  )
}

function PlanIcon() {
  return (
    <svg viewBox="0 0 24 24" className="h-5 w-5" fill="none" stroke="currentColor" strokeWidth="1.8">
      <path d="M7 6.5h10M7 12h10M7 17.5h10" />
      <path d="M5.5 6.5h.01M5.5 12h.01M5.5 17.5h.01" />
    </svg>
  )
}

function LearnIcon() {
  return (
    <svg viewBox="0 0 24 24" className="h-5 w-5" fill="none" stroke="currentColor" strokeWidth="1.8">
      <path d="M6.5 7.5A2.5 2.5 0 0 1 9 5h8.5v12.5H9a2.5 2.5 0 0 0-2.5 2.5V7.5Z" />
      <path d="M17.5 17.5H9A2.5 2.5 0 0 0 6.5 20V7.5A2.5 2.5 0 0 1 9 5" />
    </svg>
  )
}

function WhatIsHappening({
  headlines,
  dateIso,
}: {
  headlines: NewsHeadline[] | undefined
  dateIso: string | undefined
}) {
  if (!headlines || headlines.length === 0) return null

  return (
    <section className="mb-10">
      <h2 className="mb-4 font-sans text-xs font-semibold uppercase tracking-widest text-text-secondary">
        What is happening
        {dateIso ? (
          <span className="ml-2 font-normal normal-case tracking-normal text-text-secondary/70">
            - {formatNewsDate(dateIso)}
          </span>
        ) : null}
      </h2>
      <ul className="space-y-3">
        {headlines.map((headline) => (
          <li key={headline.url} className="border-b border-border-subtle/60 pb-3 last:border-0">
            <a
              href={headline.url}
              target="_blank"
              rel="noopener noreferrer"
              className="group block"
            >
              <p className="font-serif text-sm leading-snug text-ink group-hover:underline">
                {headline.title}
              </p>
              <div className="mt-1 flex items-baseline gap-2">
                <span className="font-sans text-[10px] uppercase tracking-wider text-text-secondary">
                  {headline.source}
                </span>
                <span className="font-sans text-[10px] text-text-secondary/70">
                  - {formatRelativeTime(headline.published_iso)}
                </span>
              </div>
            </a>
          </li>
        ))}
      </ul>
    </section>
  )
}

function formatNewsDate(iso: string): string {
  try {
    const date = new Date(`${iso}T00:00:00`)
    return date.toLocaleDateString('en-IN', {
      weekday: 'short',
      day: 'numeric',
      month: 'short',
    })
  } catch {
    return iso
  }
}

function formatRelativeTime(iso: string): string {
  try {
    const then = new Date(iso).getTime()
    const now = Date.now()
    const diffMin = Math.floor((now - then) / 60_000)
    if (diffMin < 1) return 'just now'
    if (diffMin < 60) return `${diffMin}m ago`
    const diffHr = Math.floor(diffMin / 60)
    if (diffHr < 24) return `${diffHr}h ago`
    const diffDay = Math.floor(diffHr / 24)
    return `${diffDay}d ago`
  } catch {
    return ''
  }
}

function marketLabel(market: Market): string {
  return market.replace('_INDEX', '').replace('BANKNIFTY', 'BANK NIFTY')
}

function getLearnStatus(understanding?: UnderstandingData): string {
  if (!understanding) return 'Loading'
  if ('mode' in understanding && understanding.mode === 'feed_unavailable') return 'Feed unavailable'
  if (understanding.daily_insight) return 'Ready'
  if (understanding.provenance_label) return understanding.provenance_label
  return 'Available'
}

function getLearnDetail(understanding: UnderstandingData): string {
  if ('mode' in understanding && understanding.mode === 'feed_unavailable') {
    return understanding.session_state ?? 'Waiting for live feed'
  }
  return `${understanding.read_time_seconds}s read`
}

function formatLastLogin(iso: string): string {
  try {
    return new Date(iso).toLocaleString('en-IN', {
      day: 'numeric',
      month: 'short',
      hour: '2-digit',
      minute: '2-digit',
      hour12: true,
    })
  } catch {
    return iso
  }
}

function formatSyncTime(timestamp?: number): string {
  if (!timestamp) return 'Awaiting refresh'
  try {
    return new Date(timestamp).toLocaleString('en-IN', {
      day: 'numeric',
      month: 'short',
      hour: '2-digit',
      minute: '2-digit',
      hour12: true,
    })
  } catch {
    return 'Awaiting refresh'
  }
}

function WeekendBrief({ data }: { data: BriefWeekendData & BriefNewsExtras }) {
  if (data.data_freshness === 'unavailable') {
    return (
      <div className="max-w-content mx-auto animate-slide-up px-6 py-10">
        <header className="mb-10">
          <h1 className="mb-1 font-serif text-3xl font-bold text-ink">{data.greeting}</h1>
          <p className="font-sans text-sm text-text-secondary">
            {data.date_label} - {data.session_label}
          </p>
        </header>
        <div className="rounded-2xl border border-border-subtle p-8 text-center">
          <p className="font-serif text-base leading-relaxed text-ink">
            {data.message ?? "Yug doesn't have a week recap yet."}
          </p>
          {data.next_open_label ? (
            <p className="mt-4 font-sans text-xs text-text-secondary">
              Markets open {data.next_open_label}.
            </p>
          ) : null}
        </div>
      </div>
    )
  }

  const week = data.week

  return (
    <div className="max-w-content mx-auto animate-slide-up px-6 py-10">
      <header className="mb-10">
        <h1 className="mb-1 font-serif text-3xl font-bold text-ink">{data.greeting}</h1>
        <p className="font-sans text-sm text-text-secondary">
          {data.date_label} - {data.session_label}
        </p>
      </header>

      {week ? (
        <>
          <section className="mb-10">
            <h2 className="mb-4 font-sans text-xs font-semibold uppercase tracking-widest text-text-secondary">
              Week in numbers - {week.week_start} to {week.week_end}
            </h2>
            <div className="space-y-3">
              {week.table.map((row, index) => (
                <div key={index} className="rounded-xl border border-border-subtle p-4">
                  <div className="mb-1 flex items-baseline justify-between">
                    <span className="font-sans text-sm font-semibold text-ink">{row.market}</span>
                    <span className={`font-sans text-sm tabular-nums ${row.change_pct >= 0 ? 'text-bullish-text' : 'text-bearish-text'}`}>
                      {row.change_pct >= 0 ? '+' : ''}
                      {row.change_pct.toFixed(2)}%
                    </span>
                  </div>
                  <div className="flex items-baseline justify-between text-xs tabular-nums text-text-secondary">
                    <span>Mon: {row.open_monday.toLocaleString('en-IN')}</span>
                    <span>Fri: {row.close_friday.toLocaleString('en-IN')}</span>
                  </div>
                  <div className="mt-1 flex items-baseline justify-between text-xs tabular-nums text-text-secondary">
                    <span>High: {row.high_week.toLocaleString('en-IN')}</span>
                    <span>Low: {row.low_week.toLocaleString('en-IN')}</span>
                  </div>
                  <p className="mt-2 font-sans text-xs text-text-secondary">
                    Yug held: {row.held_days}/{row.total_days} - missed: {row.missed_days}
                  </p>
                </div>
              ))}
            </div>
          </section>

          <div className="section-divider" />

          {week.story.length > 0 ? (
            <section className="mb-10">
              <h2 className="mb-3 font-sans text-xs font-semibold uppercase tracking-widest text-text-secondary">
                Story of the week
              </h2>
              <div className="space-y-2">
                {week.story.map((story, index) => (
                  <p key={index} className="font-serif text-sm leading-relaxed text-ink">{story}</p>
                ))}
              </div>
            </section>
          ) : null}

          {week.moments.length > 0 ? (
            <section className="mb-10">
              <h2 className="mb-3 font-sans text-xs font-semibold uppercase tracking-widest text-text-secondary">
                Moments of the week
              </h2>
              <ul className="space-y-2">
                {week.moments.map((moment, index) => (
                  <li key={index} className="font-serif text-sm text-ink">- {moment.note}</li>
                ))}
              </ul>
            </section>
          ) : null}
        </>
      ) : null}

      <WhatIsHappening headlines={data.news_headlines} dateIso={data.news_date_iso} />

      {data.next_open_label ? (
        <p className="mt-8 text-center font-sans text-xs italic text-text-secondary">
          Markets open {data.next_open_label}.
        </p>
      ) : null}
    </div>
  )
}

function WeekdayBrief({ data }: { data: BriefWeekdayData & BriefNewsExtras }) {
  const yesterday = data.yesterday
  const outcomeColors: Record<string, string> = {
    held: '#0A1931',
    matched: '#0A1931',
    missed: '#1A3D63',
    chop_avoided: '#4A7FA7',
  }
  const outcomeLabels: Record<string, string> = {
    held: 'held',
    matched: 'matched',
    missed: 'missed',
    chop_avoided: 'chop avoided',
  }

  return (
    <div className="max-w-content mx-auto animate-slide-up px-6 py-10">
      <header className="mb-10">
        <h1 className="mb-1 font-serif text-3xl font-bold text-ink">{data.greeting}</h1>
        <p className="font-sans text-sm text-text-secondary">
          {data.date_label} - {data.session_label}
        </p>
        {data.data_freshness === 'first_day' && data.first_run_message ? (
          <p className="mt-2 font-sans text-xs italic text-text-secondary">
            {data.first_run_message}
          </p>
        ) : null}
      </header>

      {yesterday ? (
        <section className="mb-10">
          <h2 className="mb-4 font-sans text-xs font-semibold uppercase tracking-widest text-text-secondary">
            Yesterday - {yesterday.date_label}
          </h2>

          <div className="mb-6 space-y-2">
            {yesterday.closes.map((close, index) => (
              <div key={index} className="flex items-baseline justify-between">
                <span className="font-sans text-sm text-text-secondary">{close.market}</span>
                <div className="flex items-baseline gap-2">
                  <span className="font-sans text-sm font-medium tabular-nums text-ink">
                    {close.close.toLocaleString('en-IN', { maximumFractionDigits: 2 })}
                  </span>
                  <span className={`font-sans text-xs tabular-nums ${close.change_pct >= 0 ? 'text-bullish-text' : 'text-bearish-text'}`}>
                    {close.change_pct >= 0 ? '+' : ''}
                    {close.change_pct.toFixed(2)}%
                  </span>
                </div>
              </div>
            ))}
          </div>

          {yesterday.story.length > 0 ? (
            <div className="mb-6">
              <h3 className="mb-2 font-sans text-xs font-semibold text-text-secondary">What happened</h3>
              <div className="space-y-2">
                {yesterday.story.map((story, index) => (
                  <p key={index} className="font-serif text-sm leading-relaxed text-ink">{story}</p>
                ))}
              </div>
            </div>
          ) : null}

          {yesterday.moments.length > 0 ? (
            <div className="mb-6">
              <h3 className="mb-2 font-sans text-xs font-semibold text-text-secondary">Key moments</h3>
              <ul className="space-y-2">
                {yesterday.moments.map((moment, index) => (
                  <li key={index} className="flex items-baseline gap-3">
                    <span className="w-20 flex-shrink-0 font-sans text-xs tabular-nums text-text-secondary">
                      {moment.time}
                    </span>
                    <span className="font-serif text-sm text-ink">{moment.note}</span>
                  </li>
                ))}
              </ul>
            </div>
          ) : null}

          <div className="rounded-xl border border-border-subtle p-4">
            <p className="mb-1 font-sans text-xs text-text-secondary">Yug&apos;s read vs reality</p>
            <p className="font-serif text-sm leading-relaxed text-ink">
              Yug called <span className="font-semibold">{yesterday.yug_read_vs_reality.yug_read}</span> -{' '}
              <span
                className="font-medium"
                style={{ color: outcomeColors[yesterday.yug_read_vs_reality.outcome] ?? '#1A3D63' }}
              >
                {outcomeLabels[yesterday.yug_read_vs_reality.outcome] ?? yesterday.yug_read_vs_reality.outcome}
              </span>
              . {yesterday.yug_read_vs_reality.summary}
            </p>
          </div>
        </section>
      ) : null}

      <div className="section-divider" />

      <section className="mb-10">
        <h2 className="mb-4 font-sans text-xs font-semibold uppercase tracking-widest text-text-secondary">
          While You Slept
        </h2>
        <div className="space-y-3">
          {data.while_you_slept.map((item, index) => (
            <div key={index} className="flex items-baseline justify-between">
              <span className="font-sans text-sm text-text-secondary">{item.label}</span>
              <div className="flex items-baseline gap-2">
                <span className={`font-sans text-sm tabular-nums ${item.value === 'unavailable' ? 'italic text-text-secondary' : 'font-medium text-ink'}`}>
                  {item.value}
                </span>
                {item.note ? (
                  <span className="font-sans text-xs text-text-secondary">{item.note}</span>
                ) : null}
              </div>
            </div>
          ))}
        </div>
      </section>

      <div className="section-divider" />

      <WhatIsHappening headlines={data.news_headlines} dateIso={data.news_date_iso} />

      <div className="section-divider" />

      <section className="mb-10">
        <h2 className="mb-4 font-sans text-xs font-semibold uppercase tracking-widest text-text-secondary">
          Today
        </h2>
        <h3 className="mb-2 font-serif text-lg font-semibold text-ink">
          {data.today_setup.headline}
        </h3>
        <p className="mb-4 font-serif text-sm leading-relaxed text-ink">
          {data.today_setup.summary}
        </p>
        <p className="mb-4 font-sans text-xs text-text-secondary">
          {data.today_setup.first_read_label}
        </p>
        <ul className="space-y-1.5">
          {data.today_setup.calendar.map((event, index) => (
            <li key={index} className="flex items-baseline gap-3">
              <span className="w-20 flex-shrink-0 font-sans text-xs tabular-nums text-text-secondary">
                {event.time}
              </span>
              <span className="font-sans text-sm text-ink">{event.event}</span>
              <span className="font-sans text-xs text-text-secondary">{event.impact}</span>
            </li>
          ))}
        </ul>
      </section>

      <a href="/clarity" className="btn-primary block w-full text-center">Open Clarity</a>
    </div>
  )
}
