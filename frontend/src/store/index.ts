import { create } from 'zustand'
import type { Market, UMSVData, UserProfileData } from '@/lib/types'
import { clearStoredToken, getStoredToken, storeToken } from '@/lib/api'

type AuthStatus = 'idle' | 'loading' | 'success' | 'error'

interface YugStore {
  token: string | null
  currentUser: UserProfileData | null
  authReady: boolean
  authStatus: AuthStatus
  authError: string | null
  authRequestLocked: boolean
  setAuth: (token: string, refreshToken: string) => void
  beginAuthBootstrap: () => void
  beginAuthRequest: () => boolean
  setCurrentUser: (user: UserProfileData | null) => void
  failAuthRequest: (message: string | null) => void
  resetAuthRequest: () => void
  setAuthReady: (ready: boolean) => void
  clearAuth: () => void
  profileRevision: number
  markProfileUpdated: () => void

  activeMarket: Market
  setActiveMarket: (market: Market) => void

  umsvData: Partial<Record<Market, UMSVData>>
  setUMSV: (market: Market, data: UMSVData) => void

  wsConnected: boolean
  setWsConnected: (value: boolean) => void

  plannerOpensToday: number
  incrementPlannerOpens: () => void
  lastPlanTimestamp: number | null
  setLastPlanTimestamp: (timestamp: number) => void

  allAligned: boolean
  alignedState: string | null
  setAlignment: (aligned: boolean, state: string | null) => void
}

export const useYugStore = create<YugStore>((set, get) => ({
  token: getStoredToken(),
  currentUser: null,
  authReady: false,
  authStatus: 'idle',
  authError: null,
  authRequestLocked: false,
  setAuth: (token, refreshToken) => {
    storeToken(token, refreshToken)
    set((state) => ({
      token,
      currentUser: null,
      authReady: false,
      authStatus: 'loading',
      authError: null,
      authRequestLocked: true,
      profileRevision: state.profileRevision + 1,
    }))
  },
  beginAuthBootstrap: () => set((state) => ({
    currentUser: null,
    authReady: false,
    authStatus: state.token ? 'loading' : 'idle',
    authError: null,
    authRequestLocked: false,
    profileRevision: state.profileRevision + 1,
  })),
  beginAuthRequest: () => {
    if (get().authRequestLocked) return false
    set({
      authStatus: 'loading',
      authError: null,
      authRequestLocked: true,
    })
    return true
  },
  setCurrentUser: (user) => {
    if (import.meta.env.DEV && import.meta.env.VITE_AUTH_DEBUG === 'true') {
      console.debug('[AUTH] currentUser assignment', {
        email: user?.email ?? null,
        userId: user?.user_id ?? null,
        isAdmin: user?.is_admin ?? null,
      })
    }
    set((state) => ({
      currentUser: user,
      authReady: true,
      authStatus: user ? 'success' : 'idle',
      authError: null,
      authRequestLocked: false,
      profileRevision: state.profileRevision + (user ? 1 : 0),
    }))
  },
  failAuthRequest: (message) => set({
    authStatus: 'error',
    authError: message,
    authRequestLocked: false,
  }),
  resetAuthRequest: () => set({
    authStatus: 'idle',
    authError: null,
    authRequestLocked: false,
  }),
  setAuthReady: (ready) => set((state) => ({
    authReady: ready,
    authStatus: ready && !state.token && !state.currentUser ? 'idle' : state.authStatus,
  })),
  clearAuth: () => {
    clearStoredToken()
    set((state) => ({
      token: null,
      currentUser: null,
      authReady: true,
      authStatus: 'idle',
      authError: null,
      authRequestLocked: false,
      profileRevision: state.profileRevision + 1,
    }))
  },
  profileRevision: 0,
  markProfileUpdated: () => set((state) => ({ profileRevision: state.profileRevision + 1 })),

  activeMarket: 'NIFTY_INDEX',
  setActiveMarket: (market) => set({ activeMarket: market }),

  umsvData: {},
  setUMSV: (market, data) => set((state) => ({ umsvData: { ...state.umsvData, [market]: data } })),

  wsConnected: false,
  setWsConnected: (value) => set({ wsConnected: value }),

  plannerOpensToday: 0,
  incrementPlannerOpens: () => set((state) => ({ plannerOpensToday: state.plannerOpensToday + 1 })),
  lastPlanTimestamp: null,
  setLastPlanTimestamp: (timestamp) => set({ lastPlanTimestamp: timestamp }),

  allAligned: false,
  alignedState: null,
  setAlignment: (aligned, state) => set({ allAligned: aligned, alignedState: state }),
}))
