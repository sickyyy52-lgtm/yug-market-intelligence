import { type ReactNode } from 'react'
import { useLocation } from 'react-router-dom'
import { NavBar } from '@/components/ui/NavBar'
import { PageTransition } from '@/components/ui/Motion'
import { SurfaceCard } from '@/components/ui/SurfaceCard'
import { cn } from '@/lib/cn'
import { useYugStore } from '@/store'

const routeMeta: Record<string, { title: string; subtitle: string }> = {
  '/dashboard': {
    title: 'Dashboard',
    subtitle: 'Your market workspace at a glance.',
  },
  '/profile': {
    title: 'Profile',
    subtitle: 'Your account details and session controls.',
  },
  '/brief': {
    title: 'Brief',
    subtitle: 'Your daily market summary.',
  },
  '/clarity': {
    title: 'Clarity',
    subtitle: 'Live signal and context.',
  },
  '/plan': {
    title: 'Plan',
    subtitle: 'Trading structure and fit.',
  },
  '/understanding': {
    title: 'Learn',
    subtitle: 'Plain-English market understanding.',
  },
  '/settings/dhan-token': {
    title: 'Token',
    subtitle: 'Admin feed token management.',
  },
}

export function AppShell({ children }: { children: ReactNode }) {
  const location = useLocation()
  const authReady = useYugStore((state) => state.authReady)
  const activeMarket = useYugStore((state) => state.activeMarket)
  const isConnected = useYugStore((state) => state.wsConnected)

  const meta = routeMeta[location.pathname] ?? routeMeta['/dashboard']
  const isDashboardRoute = location.pathname === '/dashboard'
  const isProfileRoute = location.pathname === '/profile'

  if (!authReady) {
    return null
  }

  return (
    <div className="min-h-dvh bg-canvas">
      <NavBar />

      <main
        className={cn(
          'mx-auto w-full px-4 pb-24 pt-5 sm:px-6 sm:pt-6 lg:px-8 lg:pb-8',
          isDashboardRoute ? 'max-w-[1380px]' : 'max-w-6xl',
        )}
      >
        <section
          className={cn(
            'mx-auto w-full space-y-4 lg:space-y-5',
            isDashboardRoute ? 'max-w-none' : isProfileRoute ? 'max-w-3xl' : 'max-w-5xl',
          )}
        >
          {isDashboardRoute ? null : (
            <>
              <div className="space-y-3 px-1 py-1 lg:hidden">
                <div>
                  <h1 className="text-xl font-semibold text-ink">{meta.title}</h1>
                  <p className="mt-1 text-sm text-text-secondary">{meta.subtitle}</p>
                </div>
                {isProfileRoute ? null : (
                  <div className="flex flex-wrap gap-2">
                    <span className="metric-chip">
                      {activeMarket.replace('_INDEX', '').replace('BANKNIFTY', 'BANK NIFTY')}
                    </span>
                    <span className="metric-chip">
                      {isConnected ? 'Live connected' : 'Live syncing'}
                    </span>
                  </div>
                )}
              </div>

              <SurfaceCard className="hidden p-6 lg:block">
                <div className="flex flex-col gap-4 sm:flex-row sm:items-end sm:justify-between">
                  <div>
                    <h1 className="text-2xl font-semibold text-ink">{meta.title}</h1>
                    <p className="mt-2 text-sm text-text-secondary">{meta.subtitle}</p>
                  </div>
                  {isProfileRoute ? null : (
                    <div className="flex flex-wrap gap-2">
                      <span className="metric-chip">
                        {activeMarket.replace('_INDEX', '').replace('BANKNIFTY', 'BANK NIFTY')}
                      </span>
                      <span className="metric-chip">
                        {isConnected ? 'Live connected' : 'Live syncing'}
                      </span>
                    </div>
                  )}
                </div>
              </SurfaceCard>
            </>
          )}

          <PageTransition key={location.pathname}>
            {children}
          </PageTransition>
        </section>
      </main>
    </div>
  )
}
