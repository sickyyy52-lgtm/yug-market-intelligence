import { useEffect, useMemo, useRef, useState } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { NavLink, useLocation } from 'react-router-dom'
import { useYugStore } from '@/store'
import { YugMark } from '@/components/ui/YugMark'
import { cn } from '@/lib/cn'
import { yugApi } from '@/lib/api'
import { buildInitials } from '@/lib/profile'
import { useMarketSession } from '@/market_session'

const navItems = [
  { label: 'Home', to: '/dashboard', icon: <HomeIcon /> },
  { label: 'Brief', to: '/brief', icon: <BriefIcon /> },
  { label: 'Clarity', to: '/clarity', icon: <ClarityIcon /> },
  { label: 'Plan', to: '/plan', icon: <PlanIcon /> },
  { label: 'Learn', to: '/understanding', icon: <LearnIcon /> },
]

const routeLabels: Record<string, string> = {
  '/dashboard': 'Home',
  '/brief': 'Brief',
  '/clarity': 'Clarity',
  '/plan': 'Plan',
  '/understanding': 'Learn',
  '/profile': 'Profile',
  '/settings/dhan-token': 'Token',
}

export function NavBar() {
  const location = useLocation()
  const queryClient = useQueryClient()
  const token = useYugStore((state) => state.token)
  const authReady = useYugStore((state) => state.authReady)
  const currentUser = useYugStore((state) => state.currentUser)
  const profileRevision = useYugStore((state) => state.profileRevision)
  const [notificationsOpen, setNotificationsOpen] = useState(false)
  const notificationsRef = useRef<HTMLDivElement | null>(null)
  const userEmail = currentUser?.email?.toLowerCase() ?? ''
  const isAdmin = Boolean(currentUser?.is_admin)
  const { clock } = useMarketSession()
  const { data: briefData } = useQuery({
    queryKey: ['brief', token ?? 'no-token', userEmail || 'no-email', profileRevision],
    queryFn: yugApi.getBrief,
    enabled: !!token,
    staleTime: 5 * 60 * 1000,
    retry: 1,
  })

  useEffect(() => {
    function handleClickOutside(event: MouseEvent) {
      if (!notificationsRef.current?.contains(event.target as Node)) {
        setNotificationsOpen(false)
      }
    }

    function handleEscape(event: KeyboardEvent) {
      if (event.key === 'Escape') {
        setNotificationsOpen(false)
      }
    }

    document.addEventListener('mousedown', handleClickOutside)
    document.addEventListener('keydown', handleEscape)
    return () => {
      document.removeEventListener('mousedown', handleClickOutside)
      document.removeEventListener('keydown', handleEscape)
    }
  }, [])

  const displayName = currentUser?.full_name ?? 'Yug User'
  const displayEmail = currentUser?.email ?? ''
  const initials = buildInitials(displayName, displayEmail)
  const headerLabel = routeLabels[location.pathname] ?? 'Workspace'
  const notifications = useMemo(() => {
    const items = []
    if (briefData) {
      items.push({
        title: 'Daily Brief Ready',
        detail: briefData.mode === 'weekend'
          ? briefData.session_label
          : briefData.today_setup.headline,
      })
    }
    if (clock) {
      items.push({
        title: clock.is_live_facing ? 'Market Live' : 'Market Closed',
        detail: clock.is_live_facing
          ? clock.state_label
          : (clock.next_open_label ?? clock.state_label),
      })
    }
    if (currentUser) {
      items.push({
        title: 'Welcome Back',
        detail: currentUser.full_name || currentUser.email,
      })
    }
    return items.slice(0, 3)
  }, [briefData, clock, currentUser])

  function refreshDashboardQueries() {
    void queryClient.invalidateQueries({ queryKey: ['brief'] })
    void queryClient.invalidateQueries({ queryKey: ['market-clock'] })
    void queryClient.invalidateQueries({ queryKey: ['understanding'] })
  }

  if (!authReady) {
    return null
  }

  return (
    <>
      <header className="sticky top-0 z-20 border-b border-panel-border bg-white/95 backdrop-blur supports-[backdrop-filter]:bg-white/88">
        <div className="mx-auto flex max-w-[1380px] items-center justify-between gap-3 px-4 py-3 sm:px-6 lg:px-8">
          <div className="flex min-w-0 items-center gap-3">
            <YugMark compact />
            <div className="min-w-0 lg:hidden">
              <p className="text-[10px] font-semibold uppercase tracking-[0.2em] text-text-secondary">
                Market Intelligence
              </p>
              <p className="truncate text-sm font-semibold text-ink">{headerLabel}</p>
            </div>
          </div>

          <nav className="hidden items-center gap-1 lg:flex">
            {navItems.map((item) => (
              <NavLink
                key={item.to}
                to={item.to}
                onClick={item.to === '/dashboard' ? refreshDashboardQueries : undefined}
                className={({ isActive }) => cn('nav-item flex items-center gap-2', isActive && 'active')}
              >
                <span className="text-current/80">{item.icon}</span>
                <span>{item.label}</span>
              </NavLink>
            ))}
            {isAdmin ? (
              <NavLink
                to="/settings/dhan-token"
                className={({ isActive }) => cn('nav-item flex items-center gap-2', isActive && 'active')}
              >
                <TokenIcon />
                <span>Token</span>
              </NavLink>
            ) : null}
          </nav>

          <div className="flex items-center gap-2">
            {isAdmin ? (
              <NavLink
                to="/settings/dhan-token"
                className={({ isActive }) => cn(
                  'inline-flex h-10 items-center rounded-full border border-panel-border px-3 text-xs font-semibold uppercase tracking-[0.16em] text-text-secondary transition-colors duration-180 hover:border-brand-accent hover:text-brand-secondary lg:hidden',
                  isActive && 'border-brand-accent bg-panel-muted text-brand-secondary',
                )}
              >
                Token
              </NavLink>
            ) : null}

            <div className="relative" ref={notificationsRef}>
              <button
                type="button"
                aria-label="Open notifications"
                aria-expanded={notificationsOpen}
                onClick={() => setNotificationsOpen((open) => !open)}
                className="relative flex h-10 w-10 items-center justify-center rounded-full bg-panel-muted text-ink transition-colors duration-180 hover:bg-panel-border/70"
              >
                <BellIcon />
                {notifications.length > 0 ? (
                  <span className="absolute -right-0.5 -top-0.5 flex h-4 min-w-4 items-center justify-center rounded-full bg-brand px-1 text-[10px] font-semibold leading-none text-white">
                    {notifications.length}
                  </span>
                ) : null}
              </button>

              {notificationsOpen ? (
                <div className="absolute right-0 z-30 mt-3 w-[min(22rem,calc(100vw-2rem))] rounded-2xl border border-panel-border bg-white p-3 shadow-lg">
                  <div className="mb-2 px-2">
                    <p className="text-xs font-semibold uppercase tracking-[0.22em] text-text-secondary">
                      Notifications
                    </p>
                  </div>
                  <div className="space-y-2">
                    {notifications.map((item) => (
                      <div key={item.title} className="rounded-xl border border-panel-border/80 px-3 py-2.5">
                        <p className="text-sm font-medium text-ink">{item.title}</p>
                        <p className="mt-1 text-xs leading-5 text-text-secondary">{item.detail}</p>
                      </div>
                    ))}
                  </div>
                </div>
              ) : null}
            </div>

            <NavLink
              to="/profile"
              aria-label="Open profile"
              className={({ isActive }) => cn(
                'flex h-10 w-10 items-center justify-center rounded-full bg-panel-muted text-sm font-semibold text-ink transition-colors duration-180 hover:bg-panel-border/70',
                isActive && 'bg-ink text-white',
              )}
            >
              {initials}
            </NavLink>
          </div>
        </div>
      </header>

      <nav className="fixed inset-x-0 bottom-0 z-20 border-t border-panel-border bg-white/96 px-2 pb-[calc(env(safe-area-inset-bottom,0px)+0.5rem)] pt-2 backdrop-blur supports-[backdrop-filter]:bg-white/90 lg:hidden">
        <div className="mx-auto grid max-w-lg grid-cols-5 gap-1">
          {navItems.map((item) => (
            <NavLink
              key={item.to}
              to={item.to}
              onClick={item.to === '/dashboard' ? refreshDashboardQueries : undefined}
              className={({ isActive }) => cn('mobile-nav-item', isActive && 'active')}
            >
              <span className="text-current/80">{item.icon}</span>
              <span>{item.label}</span>
            </NavLink>
          ))}
        </div>
      </nav>
    </>
  )
}

function BellIcon() {
  return (
    <svg
      aria-hidden="true"
      viewBox="0 0 24 24"
      className="h-4.5 w-4.5"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.8"
      strokeLinecap="round"
      strokeLinejoin="round"
    >
      <path d="M15 17h5l-1.4-1.4A2 2 0 0 1 18 14.2V11a6 6 0 1 0-12 0v3.2a2 2 0 0 1-.6 1.4L4 17h5" />
      <path d="M9.5 17a2.5 2.5 0 0 0 5 0" />
    </svg>
  )
}

function HomeIcon() {
  return (
    <svg aria-hidden="true" viewBox="0 0 24 24" className="h-4 w-4" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round">
      <path d="M4.5 10.5 12 4l7.5 6.5" />
      <path d="M7.5 9.5v9h9v-9" />
    </svg>
  )
}

function BriefIcon() {
  return (
    <svg aria-hidden="true" viewBox="0 0 24 24" className="h-4 w-4" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round">
      <path d="M6.5 5.5h11a1 1 0 0 1 1 1v11a1 1 0 0 1-1 1h-11a1 1 0 0 1-1-1v-11a1 1 0 0 1 1-1Z" />
      <path d="M8.5 9h7M8.5 12h7M8.5 15h4.5" />
    </svg>
  )
}

function ClarityIcon() {
  return (
    <svg aria-hidden="true" viewBox="0 0 24 24" className="h-4 w-4" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round">
      <path d="M5.5 16.5 10 12l3 2.5 5.5-6" />
      <path d="M6 6.5h12A1.5 1.5 0 0 1 19.5 8v8A1.5 1.5 0 0 1 18 17.5H6A1.5 1.5 0 0 1 4.5 16V8A1.5 1.5 0 0 1 6 6.5Z" />
    </svg>
  )
}

function PlanIcon() {
  return (
    <svg aria-hidden="true" viewBox="0 0 24 24" className="h-4 w-4" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round">
      <path d="M7 6.5h10M7 12h10M7 17.5h10" />
      <path d="M5.5 6.5h.01M5.5 12h.01M5.5 17.5h.01" />
    </svg>
  )
}

function LearnIcon() {
  return (
    <svg aria-hidden="true" viewBox="0 0 24 24" className="h-4 w-4" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round">
      <path d="M6.5 7.5A2.5 2.5 0 0 1 9 5h8.5v12.5H9a2.5 2.5 0 0 0-2.5 2.5V7.5Z" />
      <path d="M17.5 17.5H9A2.5 2.5 0 0 0 6.5 20V7.5A2.5 2.5 0 0 1 9 5" />
    </svg>
  )
}

function TokenIcon() {
  return (
    <svg aria-hidden="true" viewBox="0 0 24 24" className="h-4 w-4" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round">
      <path d="M5.5 12h13" />
      <path d="M12 5.5v13" />
      <circle cx="12" cy="12" r="7.5" />
    </svg>
  )
}
