import { useEffect, useRef, type ReactNode } from 'react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { BrowserRouter, Navigate, Route, Routes } from 'react-router-dom'
import { AppShell } from '@/components/layout/AppShell'
import { AppBootSplash } from '@/components/ui/AppBootSplash'
import { WhatsAppButton } from '@/components/ui/WhatsAppButton'
import { AUTH_INVALID_EVENT, authApi } from '@/lib/api'
import { MarketSessionProvider } from '@/market_session'
import { AdminRotateToken } from '@/screens/AdminRotateToken'
import { Clarity } from '@/screens/Clarity'
import { DailyBrief } from '@/screens/DailyBrief'
import { ForgotPassword } from '@/screens/ForgotPassword'
import { Login } from '@/screens/Login'
import { Profile } from '@/screens/Profile'
import { Signup } from '@/screens/Signup'
import { TradePlanner } from '@/screens/TradePlanner'
import { Understanding } from '@/screens/Understanding'
import { useYugStore } from '@/store'

const queryClient = new QueryClient({
  defaultOptions: {
    queries: { retry: 2, staleTime: 30_000 },
  },
})

let authBootstrapPromise: Promise<void> | null = null

function AppLayout({ children }: { children: ReactNode }) {
  return <AppShell>{children}</AppShell>
}

function getLegacyAuthPersistenceSnapshot() {
  try {
    return {
      legacyUserEmail: localStorage.getItem('yug_user_email'),
      legacyProfileKeys: Object.keys(localStorage).filter((key) => key.startsWith('yug_profile:')),
    }
  } catch {
    return {
      legacyUserEmail: null,
      legacyProfileKeys: [] as string[],
    }
  }
}

function clearLegacyAuthPersistence() {
  try {
    localStorage.removeItem('yug_user_email')
    Object.keys(localStorage)
      .filter((key) => key.startsWith('yug_profile:'))
      .forEach((key) => localStorage.removeItem(key))
  } catch {
    // ignore local cleanup failures
  }
}

function AuthBootstrap({ children }: { children: ReactNode }) {
  const token = useYugStore((state) => state.token)
  const clearAuth = useYugStore((state) => state.clearAuth)
  const beginAuthBootstrap = useYugStore((state) => state.beginAuthBootstrap)
  const beginAuthRequest = useYugStore((state) => state.beginAuthRequest)
  const failAuthRequest = useYugStore((state) => state.failAuthRequest)
  const setCurrentUser = useYugStore((state) => state.setCurrentUser)
  const authReady = useYugStore((state) => state.authReady)
  const setAuthReady = useYugStore((state) => state.setAuthReady)
  const clearAuthRef = useRef(clearAuth)
  const setAuthReadyRef = useRef(setAuthReady)
  const setCurrentUserRef = useRef(setCurrentUser)
  const beginAuthBootstrapRef = useRef(beginAuthBootstrap)
  const beginAuthRequestRef = useRef(beginAuthRequest)
  const failAuthRequestRef = useRef(failAuthRequest)

  clearAuthRef.current = clearAuth
  setAuthReadyRef.current = setAuthReady
  setCurrentUserRef.current = setCurrentUser
  beginAuthBootstrapRef.current = beginAuthBootstrap
  beginAuthRequestRef.current = beginAuthRequest
  failAuthRequestRef.current = failAuthRequest

  useEffect(() => {
    function handleInvalidAuth() {
      clearAuth()
    }

    window.addEventListener(AUTH_INVALID_EVENT, handleInvalidAuth)
    return () => {
      window.removeEventListener(AUTH_INVALID_EVENT, handleInvalidAuth)
    }
  }, [clearAuth])

  useEffect(() => {
    let active = true

    if (!authBootstrapPromise) {
      authBootstrapPromise = (async () => {
        beginAuthBootstrapRef.current()

        if (!token) {
          if (import.meta.env.DEV && import.meta.env.VITE_AUTH_DEBUG === 'true') {
            console.debug('[AUTH_BOOT] no token, finishing bootstrap', {
              persistedState: getLegacyAuthPersistenceSnapshot(),
            })
          }
          clearLegacyAuthPersistence()
          setAuthReadyRef.current(true)
          return
        }

        beginAuthRequestRef.current()
        if (import.meta.env.DEV && import.meta.env.VITE_AUTH_DEBUG === 'true') {
          console.debug('[AUTH_BOOT] start', {
            hasToken: true,
            persistedState: getLegacyAuthPersistenceSnapshot(),
          })
        }
        clearLegacyAuthPersistence()
        try {
          const currentUser = await authApi.getCurrentUser()
          if (import.meta.env.DEV && import.meta.env.VITE_AUTH_DEBUG === 'true') {
            console.debug('[AUTH_BOOT] /user/me response', currentUser)
          }
          setCurrentUserRef.current(currentUser)
          if (import.meta.env.DEV && import.meta.env.VITE_AUTH_DEBUG === 'true') {
            console.debug('[AUTH_BOOT] end', { success: true, email: currentUser.email })
          }
        } catch (error: unknown) {
          const response = (error as { response?: { status?: number } })?.response
          if (import.meta.env.DEV && import.meta.env.VITE_AUTH_DEBUG === 'true') {
            console.debug('[AUTH_BOOT] end', { success: false, status: response?.status ?? null })
          }
          clearAuthRef.current()
          failAuthRequestRef.current(
            response?.status === 401
              ? 'Your session expired. Please sign in again.'
              : 'We could not restore your session. Please sign in again.',
          )
        }
      })()
    }

    void authBootstrapPromise.then(() => {
      if (!active) return
    })

    return () => {
      active = false
    }
  }, [token])

  if (!authReady) {
    return (
      <div className="flex min-h-dvh items-center justify-center bg-canvas px-4">
        <p className="text-sm text-text-secondary">Restoring your session…</p>
      </div>
    )
  }

  return <>{children}</>
}

function RequireAuth({ children }: { children: ReactNode }) {
  const token = useYugStore((state) => state.token)
  const authReady = useYugStore((state) => state.authReady)
  if (!authReady) return null
  if (!token) return <Navigate to="/login" replace />
  return <>{children}</>
}

function GuestOnlyRoute({ children }: { children: ReactNode }) {
  const token = useYugStore((state) => state.token)
  const authReady = useYugStore((state) => state.authReady)
  if (!authReady) return null
  if (token) return <Navigate to="/dashboard" replace />
  return <>{children}</>
}

function EntryRoute() {
  const token = useYugStore((state) => state.token)
  const authReady = useYugStore((state) => state.authReady)
  if (!authReady) return null
  return <Navigate to={token ? '/dashboard' : '/login'} replace />
}

function AppRoutes() {
  return (
    <Routes>
      <Route path="/welcome" element={<EntryRoute />} />
      <Route path="/login" element={<GuestOnlyRoute><Login /></GuestOnlyRoute>} />
      <Route path="/signup" element={<GuestOnlyRoute><Signup /></GuestOnlyRoute>} />
      <Route path="/forgot-password" element={<GuestOnlyRoute><ForgotPassword /></GuestOnlyRoute>} />
      <Route path="/" element={<EntryRoute />} />
      <Route
        path="/dashboard"
        element={<RequireAuth><AppLayout><DailyBrief /></AppLayout></RequireAuth>}
      />
      <Route
        path="/profile"
        element={<RequireAuth><AppLayout><Profile /></AppLayout></RequireAuth>}
      />
      <Route
        path="/brief"
        element={<RequireAuth><AppLayout><DailyBrief /></AppLayout></RequireAuth>}
      />
      <Route
        path="/clarity"
        element={<RequireAuth><AppLayout><Clarity /></AppLayout></RequireAuth>}
      />
      <Route
        path="/plan"
        element={<RequireAuth><AppLayout><TradePlanner /></AppLayout></RequireAuth>}
      />
      <Route
        path="/understanding"
        element={<RequireAuth><AppLayout><Understanding /></AppLayout></RequireAuth>}
      />
      <Route
        path="/settings/dhan-token"
        element={<RequireAuth><AppLayout><AdminRotateToken /></AppLayout></RequireAuth>}
      />
      <Route path="*" element={<Navigate to="/" replace />} />
    </Routes>
  )
}

export default function App() {
  return (
    <QueryClientProvider client={queryClient}>
      <MarketSessionProvider>
        <BrowserRouter>
          <AppBootSplash />
          <AuthBootstrap>
            <AppRoutes />
            <WhatsAppButton />
          </AuthBootstrap>
        </BrowserRouter>
      </MarketSessionProvider>
    </QueryClientProvider>
  )
}
