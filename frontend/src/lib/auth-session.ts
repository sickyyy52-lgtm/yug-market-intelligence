import { authApi, type TokenPair } from '@/lib/api'
import { triggerAppSplash } from '@/lib/app-splash'
import { useYugStore } from '@/store'

function normaliseEmail(email: string): string {
  return email.trim().toLowerCase()
}

export async function establishAuthenticatedSession(
  tokens: TokenPair,
  fallbackEmail: string,
) {
  const store = useYugStore.getState()
  const normalizedEmail = normaliseEmail(fallbackEmail)

  if (import.meta.env.DEV && import.meta.env.VITE_AUTH_DEBUG === 'true') {
    console.debug('[AUTH] establish session start', {
      fallbackEmail: normalizedEmail,
      hasAccessToken: Boolean(tokens.access_token),
      hasRefreshToken: Boolean(tokens.refresh_token),
    })
  }
  store.setAuth(tokens.access_token, tokens.refresh_token)

  try {
    const currentUser = await authApi.getCurrentUser()
    if (import.meta.env.DEV && import.meta.env.VITE_AUTH_DEBUG === 'true') {
      console.debug('[AUTH] /user/me response after auth', currentUser)
    }
    useYugStore.getState().setCurrentUser(currentUser)
    if (import.meta.env.DEV && import.meta.env.VITE_AUTH_DEBUG === 'true') {
      console.debug('[AUTH] establish session end', { email: currentUser.email })
    }
    return currentUser
  } catch (error) {
    const message = 'We could not finish signing you in. Please try again.'
    if (import.meta.env.DEV && import.meta.env.VITE_AUTH_DEBUG === 'true') {
      console.debug('[AUTH] establish session failed', error)
    }
    useYugStore.getState().clearAuth()
    useYugStore.getState().failAuthRequest(message)
    throw error
  }
}

export async function completeAuthenticatedEntry(
  tokens: TokenPair,
  fallbackEmail: string,
) {
  const currentUser = await establishAuthenticatedSession(tokens, fallbackEmail)
  await triggerAppSplash('auth', 1700)
  return currentUser
}
