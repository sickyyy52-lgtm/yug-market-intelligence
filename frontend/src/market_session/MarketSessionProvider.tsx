/**
 * Market Session Provider — wraps the entire app.
 *
 * Polls /api/v1/market/clock every 30 seconds and exposes the current
 * session state via the useMarketSession() hook.  All screens and
 * components consult this to decide what mode to render.
 *
 * No auth required — the endpoint is public.
 */
import { createContext, useContext, type ReactNode } from 'react'
import { useQuery } from '@tanstack/react-query'
import { yugApi } from '@/lib/api'
import type { MarketClockInfo, SessionStateName } from '@/lib/types'

const LIVE_FACING: Set<SessionStateName> = new Set([
  'CALIBRATING', 'LIVE', 'CLOSING_HOUR',
])

interface SessionContextValue {
  clock: MarketClockInfo | null
  isLoading: boolean
  isLiveFacing: boolean
  state: SessionStateName | null
  stateLabel: string
}

const MarketSessionContext = createContext<SessionContextValue | null>(null)

export function MarketSessionProvider({ children }: { children: ReactNode }) {
  const { data, isLoading } = useQuery({
    queryKey: ['market-clock'],
    queryFn: yugApi.getMarketClock,
    staleTime: 30_000,
    refetchInterval: 30_000,
    refetchOnWindowFocus: true,
    retry: 1,
  })

  const value: SessionContextValue = {
    clock: data ?? null,
    isLoading,
    isLiveFacing: data ? LIVE_FACING.has(data.state) : false,
    state: data?.state ?? null,
    stateLabel: data?.state_label ?? 'Loading…',
  }

  return (
    <MarketSessionContext.Provider value={value}>
      {children}
    </MarketSessionContext.Provider>
  )
}

export function useMarketSession(): SessionContextValue {
  const ctx = useContext(MarketSessionContext)
  if (!ctx) {
    throw new Error('useMarketSession must be used inside <MarketSessionProvider>')
  }
  return ctx
}
