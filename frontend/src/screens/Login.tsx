import { useRef, useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { AuthShell } from '@/components/layout/AuthShell'
import { Reveal } from '@/components/ui/Motion'
import { completeAuthenticatedEntry } from '@/lib/auth-session'
import { TextField } from '@/components/ui/TextField'
import { authApi, isTokenPair } from '@/lib/api'
import { useYugStore } from '@/store'

function getLoginErrorMessage(payload: unknown): string {
  if (!payload) return 'Could not sign in. Please try again.'
  if (typeof payload === 'string') return payload
  if (typeof payload === 'object') {
    const candidate = payload as { detail?: unknown; message?: unknown }
    if (typeof candidate.detail === 'string' && candidate.detail.trim()) {
      return candidate.detail
    }
    if (typeof candidate.message === 'string' && candidate.message.trim()) {
      return candidate.message
    }
  }
  return 'Could not sign in. Please try again.'
}

export function Login() {
  const navigate = useNavigate()
  const beginAuthRequest = useYugStore((state) => state.beginAuthRequest)
  const failAuthRequest = useYugStore((state) => state.failAuthRequest)
  const resetAuthRequest = useYugStore((state) => state.resetAuthRequest)

  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [notice, setNotice] = useState<string | null>(null)
  const submitLockRef = useRef(false)

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault()
    if (submitLockRef.current || !email.trim() || !password) return

    if (!beginAuthRequest()) return

    const normalizedEmail = email.trim().toLowerCase()
    submitLockRef.current = true
    setLoading(true)
    setError(null)
    setNotice('Verifying credentials…')

    try {
      const res = await authApi.login(normalizedEmail, password)
      if (!isTokenPair(res)) {
        const message = getLoginErrorMessage(res)
        failAuthRequest(message)
        setError(message)
        setNotice(null)
        return
      }
      setError(null)
      setNotice('Opening your workspace…')
      await completeAuthenticatedEntry(res, normalizedEmail)
      navigate('/dashboard', { replace: true })
    } catch (err: unknown) {
      const e = err as { response?: { status?: number; data?: unknown } }
      if (e?.response?.status === 429) {
        resetAuthRequest()
        setError(null)
        setNotice('Verifying credentials… Please wait a moment and try again.')
        return
      }
      const message = getLoginErrorMessage(e?.response?.data)
      failAuthRequest(message)
      setError(message)
      setNotice(null)
    } finally {
      submitLockRef.current = false
      setLoading(false)
    }
  }

  return (
    <AuthShell
      title="Sign In"
      subtitle="Use your email and password to access YUG."
      footer={(
        <div className="flex items-center justify-between gap-3 text-sm">
          <Link to="/forgot-password" className="text-text-secondary hover:text-ink">
            Forgot password?
          </Link>
          <Link to="/signup" className="text-brand hover:text-brand">
            Create Account
          </Link>
        </div>
      )}
    >
      <form onSubmit={handleSubmit} className="space-y-4">
        <Reveal delay={40}>
          <TextField
            label="Email"
            type="email"
            autoComplete="email"
            value={email}
            onChange={(event) => setEmail(event.target.value)}
            placeholder="you@example.com"
            required
            autoFocus
          />
        </Reveal>

        <Reveal delay={80}>
          <TextField
            label="Password"
            type="password"
            autoComplete="current-password"
            value={password}
            onChange={(event) => setPassword(event.target.value)}
            placeholder="Enter your password"
            required
          />
        </Reveal>

        {loading || notice ? (
          <div className="rounded-md border border-panel-border bg-panel-muted px-4 py-3 text-sm text-text-secondary">
            {notice ?? 'Verifying credentials…'}
          </div>
        ) : null}

        {error ? (
          <div className="rounded-md border border-bearish/20 bg-bearish-bg px-4 py-3 text-sm text-bearish-text">
            {error}
          </div>
        ) : null}

        <button
          type="submit"
          disabled={loading || !email.trim() || !password}
          className="btn-primary w-full"
        >
          {loading ? 'Verifying…' : 'Sign In'}
        </button>

        <Link to="/signup" className="btn-secondary w-full">
          Create Account
        </Link>
      </form>
    </AuthShell>
  )
}
